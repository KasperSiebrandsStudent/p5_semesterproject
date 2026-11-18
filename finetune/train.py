"""Fine-tune FunctionGemma as the router: the base model frozen, LoRA adapters trained.

    pip install -r finetune/requirements.txt
    hf auth login                     # once, after accepting the Gemma licence on the model page
    python -m finetune.build_dataset
    python -m finetune.train          # -> finetune/output/adapter and finetune/output/merged
    python -m finetune.evaluate --local finetune/output/merged
    python -m finetune.sync           # -> the cluster CUDA Transformers service

Every example is rendered with the model's own chat template, with the tools of
models/tool.py and the prompt the chat uses, so the model is trained on exactly
the input it gets in the chat. The loss is only on the call the model must
write, not on the prompt and the tool schema.

The vocabulary of Gemma has 262,144 tokens, so logits for every position of an
800-token prompt would take gigabytes. Examples are therefore padded on the
left, so every call ends at the last position, and the model only computes
logits for the last positions, where the calls are.

Runs on CUDA, Apple Silicon (MPS) or CPU. The best epoch (lowest val loss) is
kept; the adapter is then merged into the base model and saved in bfloat16 as
safetensors, which finetune/sync.py uploads to the cluster's CUDA service.
"""

import argparse
import json
import math
import random
import time

from finetune.common import TOOLS, load_config, path, read_jsonl


def pick_device(torch):
    if torch.cuda.is_available():
        return "cuda", torch.bfloat16
    if torch.backends.mps.is_available():
        return "mps", torch.float32
    return "cpu", torch.float32


def encode(tokenizer, row, max_length):
    """Token ids and labels of one example; labels are -100 except on the call."""
    messages = row["messages"]
    prompt = tokenizer.apply_chat_template(messages[:-1], tools=TOOLS, tokenize=False, add_generation_prompt=True)
    full = tokenizer.apply_chat_template(messages, tools=TOOLS, tokenize=False)
    if not full.startswith(prompt):
        raise ValueError("The chat template does not render the prompt as the start of the example.")
    prompt_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
    full_ids = tokenizer(full, add_special_tokens=False)["input_ids"]
    if full_ids[:len(prompt_ids)] != prompt_ids:
        raise ValueError("The prompt tokenises differently on its own and inside the example.")
    if len(full_ids) > max_length:
        return None
    return {"input_ids": full_ids, "labels": [-100] * len(prompt_ids) + full_ids[len(prompt_ids):]}


def batches(examples, size, shuffle, rng):
    order = list(range(len(examples)))
    if shuffle:
        rng.shuffle(order)
    for start in range(0, len(order), size):
        yield [examples[i] for i in order[start:start + size]]


def collate(torch, batch, pad_id, device):
    """Pad on the left, so every call ends at the last position."""
    length = max(len(e["input_ids"]) for e in batch)
    ids, labels, mask = [], [], []
    for e in batch:
        pad = length - len(e["input_ids"])
        ids.append([pad_id] * pad + e["input_ids"])
        labels.append([-100] * pad + e["labels"])
        mask.append([0] * pad + [1] * len(e["input_ids"]))
    ids, labels, mask = (torch.tensor(x, device=device) for x in (ids, labels, mask))
    positions = (mask.cumsum(-1) - 1).clamp(min=0)
    # how many last positions hold a label: logits are only computed there
    first = (labels != -100).float().argmax(-1)
    keep = int(length - first.min().item())
    return ids, labels, mask, positions, keep


def loss_of(torch, model, batch, pad_id, device):
    ids, labels, mask, positions, keep = collate(torch, batch, pad_id, device)
    out = model(input_ids=ids, attention_mask=mask, position_ids=positions, logits_to_keep=keep + 1)
    logits = out.logits[:, :-1, :].float()  # position t predicts token t + 1
    targets = labels[:, -keep:]
    return torch.nn.functional.cross_entropy(
        logits.reshape(-1, logits.size(-1)), targets.reshape(-1), ignore_index=-100,
    )


def evaluate_loss(torch, model, examples, size, pad_id, device, label="val loss"):
    from tqdm import tqdm

    model.eval()
    total, count = 0.0, 0
    with torch.no_grad():
        for batch in tqdm(batches(examples, size, False, None), total=math.ceil(len(examples) / size),
                          desc=label, unit="batch", leave=False, dynamic_ncols=True):
            total += loss_of(torch, model, batch, pad_id, device).item() * len(batch)
            count += len(batch)
    model.train()
    return total / max(count, 1)


def main():
    parser = argparse.ArgumentParser(description="Fine-tune FunctionGemma with LoRA (frozen base).")
    parser.add_argument("--epochs", type=int, help="override training.epochs")
    parser.add_argument("--limit", type=int, help="use only this many train examples (a quick try)")
    args = parser.parse_args()

    import torch
    from peft import LoraConfig, PeftModel, get_peft_model
    from tqdm import tqdm
    from transformers import AutoModelForCausalLM, AutoTokenizer, get_linear_schedule_with_warmup

    config = load_config()
    settings, lora = config["training"], config["lora"]
    epochs = args.epochs or settings["epochs"]
    data_dir, output_dir = path(config["data_dir"]), path(config["output_dir"])
    device, dtype = pick_device(torch)
    rng = random.Random(config["dataset"]["seed"])
    torch.manual_seed(config["dataset"]["seed"])
    print(f"Device: {device} ({dtype})", flush=True)

    tokenizer = AutoTokenizer.from_pretrained(config["base_model"])
    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id

    def load(name):
        rows = read_jsonl(data_dir / f"{name}.jsonl")
        encoded = [encode(tokenizer, row, settings["max_length"])
                   for row in tqdm(rows, desc=f"tokenising {name}", unit="example", dynamic_ncols=True)]
        kept = [e for e in encoded if e is not None]
        print(f"{name}: {len(kept)} examples ({len(rows) - len(kept)} longer than max_length left out)", flush=True)
        return kept

    train, val = load("train"), load("val")
    if args.limit:
        train = train[:args.limit]
    lengths = [len(e["input_ids"]) for e in train]
    print(f"Tokens per example: {min(lengths)}-{max(lengths)}", flush=True)

    model = AutoModelForCausalLM.from_pretrained(config["base_model"], torch_dtype=dtype, attn_implementation="eager")
    model.to(device)
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(
        r=lora["r"], lora_alpha=lora["alpha"], lora_dropout=lora["dropout"],
        target_modules=lora["target_modules"], task_type="CAUSAL_LM",
    ))  # every base weight is frozen; only the LoRA matrices train
    model.print_trainable_parameters()

    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=settings["learning_rate"], weight_decay=settings["weight_decay"],
    )
    steps = math.ceil(len(train) / settings["batch_size"] / settings["gradient_accumulation"]) * epochs
    scheduler = get_linear_schedule_with_warmup(optimizer, int(steps * settings["warmup_ratio"]), steps)

    adapter_dir = output_dir / "adapter"
    log = {"config": config, "device": device, "epochs": [], "steps": []}
    best, step, started = math.inf, 0, time.time()
    log["val_loss_before"] = evaluate_loss(torch, model, val, settings["batch_size"], pad_id, device)
    print(f"val loss before training: {log['val_loss_before']:.4f}", flush=True)

    model.train()
    # one bar over every batch of every epoch, so its time left is for the whole training
    per_epoch = math.ceil(len(train) / settings["batch_size"])
    progress = tqdm(total=per_epoch * epochs, unit="batch", dynamic_ncols=True, smoothing=0.05)
    for epoch in range(1, epochs + 1):
        progress.set_description(f"epoch {epoch}/{epochs}")
        running = []
        for i, batch in enumerate(batches(train, settings["batch_size"], True, rng), start=1):
            loss = loss_of(torch, model, batch, pad_id, device) / settings["gradient_accumulation"]
            loss.backward()
            running.append(loss.item() * settings["gradient_accumulation"])
            if i % settings["gradient_accumulation"] == 0:
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad()
                step += 1
                if step % settings["logging_steps"] == 0:
                    mean = sum(running) / len(running)
                    log["steps"].append({"step": step, "loss": mean})
                    progress.set_postfix(loss=f"{mean:.4f}", step=f"{step}/{steps}")
                    running = []
            progress.update(1)
        val_loss = evaluate_loss(torch, model, val, settings["batch_size"], pad_id, device)
        log["epochs"].append({"epoch": epoch, "val_loss": val_loss})
        saved = val_loss < best
        if saved:
            best = val_loss
            model.save_pretrained(adapter_dir)
        tqdm.write(f"epoch {epoch}: val loss {val_loss:.4f}"
                   + (f" (best so far, adapter saved to {adapter_dir})" if saved else ""))
    progress.close()

    log["minutes"] = (time.time() - started) / 60
    log["best_val_loss"] = best

    # merge the best adapter into the base model, for Ollama
    print("Merging the adapter into the base model...", flush=True)
    base = AutoModelForCausalLM.from_pretrained(config["base_model"], torch_dtype=torch.float32)
    merged = PeftModel.from_pretrained(base, adapter_dir).merge_and_unload()
    merged = merged.to(torch.bfloat16)
    merged_dir = output_dir / "merged"
    merged.save_pretrained(merged_dir, safe_serialization=True)
    tokenizer.save_pretrained(merged_dir)
    (output_dir / "training_log.json").write_text(json.dumps(log, indent=2, default=str), encoding="utf-8")
    print(f"Done in {log['minutes']:.1f} min. Merged model: {merged_dir}", flush=True)
    print("Next: python -m finetune.evaluate --local finetune/output/merged, then python -m finetune.sync")


if __name__ == "__main__":
    main()
