"""Train the FunctionGemma router using finetune/config.yaml."""

import argparse
import json
import math
import random
import time

from finetune.common import FINETUNED_PROMPT, TOOLS, load_config, path, read_jsonl


def pick_device(torch):
    if torch.cuda.is_available():
        return "cuda", torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float32
    if torch.backends.mps.is_available():
        return "mps", torch.float32
    return "cpu", torch.float32


def render(tokenizer, messages, *, generation_prompt=False):
    text = tokenizer.apply_chat_template(
        messages, tools=TOOLS, tokenize=False, add_generation_prompt=generation_prompt,
    )
    # Match the preamble Ollama inserts after the custom developer message.
    declaration = "<start_function_declaration>"
    preamble = "You can do function calling with the following functions:"
    return text.replace(FINETUNED_PROMPT + declaration, FINETUNED_PROMPT + "\n" + preamble + declaration, 1)


def encode(tokenizer, row, max_length):
    """Mask prompt tokens so the loss is only computed on the call."""
    messages = row["messages"]
    prompt = render(tokenizer, messages[:-1], generation_prompt=True)
    full = render(tokenizer, messages)
    if not full.startswith(prompt):
        raise ValueError("The chat template does not render the prompt as the start of the example.")
    prompt_ids = tokenizer(prompt, add_special_tokens=False)["input_ids"]
    full_ids = tokenizer(full, add_special_tokens=False)["input_ids"]
    if full_ids[:len(prompt_ids)] != prompt_ids:
        raise ValueError("The prompt tokenises differently on its own and inside the example.")
    if len(full_ids) > max_length:
        raise ValueError(f"Example exceeds max_length={max_length}: {row['question']!r}")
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
    argparse.ArgumentParser(description=__doc__).parse_args()
    train_adapter(load_config())


def train_adapter(config, initial_adapter=None):
    """Train a new adapter or continue training a saved adapter with a fresh optimizer."""
    import torch
    from peft import LoraConfig, PeftModel, get_peft_model, get_peft_model_state_dict, set_peft_model_state_dict
    from tqdm import tqdm
    from transformers import AutoModelForCausalLM, AutoTokenizer, get_linear_schedule_with_warmup

    from finetune.plot_loss import save_loss_plot

    settings, lora = config["training"], config["lora"]
    epochs = settings["epochs"]
    data_dir, output_dir = path(config["data_dir"]), path(config["output_dir"])
    device, dtype = pick_device(torch)
    rng = random.Random(config["dataset"]["seed"])
    torch.manual_seed(config["dataset"]["seed"])
    print(f"Device: {device} ({dtype})", flush=True)

    base_model, revision = config["base_model"], config["base_revision"]
    tokenizer = AutoTokenizer.from_pretrained(base_model, revision=revision)
    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id

    def load(name):
        file = data_dir / f"{name}.jsonl"
        if not file.is_file():
            raise SystemExit(f"Missing {file}. Run python -m finetune.build_dataset first.")
        rows = read_jsonl(file)
        if not rows:
            raise SystemExit(f"No examples in {file}.")
        return [encode(tokenizer, row, settings["max_length"])
                for row in tqdm(rows, desc=f"tokenising {name}", unit="example")]

    train, val = load("train"), load("val")
    lengths = [len(e["input_ids"]) for e in train]
    print(f"Tokens per example: {min(lengths)}-{max(lengths)}", flush=True)

    model = AutoModelForCausalLM.from_pretrained(
        base_model, revision=revision, dtype=dtype, attn_implementation="eager",
    )
    model.to(device)
    model.config.use_cache = False
    base_config = model.config
    if initial_adapter is None:
        model = get_peft_model(model, LoraConfig(
            r=lora["r"], lora_alpha=lora["alpha"], lora_dropout=lora["dropout"],
            target_modules=lora["target_modules"], task_type="CAUSAL_LM", revision=revision,
        ))
    else:
        model = PeftModel.from_pretrained(model, initial_adapter, is_trainable=True)
    model.print_trainable_parameters()

    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=settings["learning_rate"], weight_decay=settings["weight_decay"],
    )
    accumulation = settings["gradient_accumulation"]
    per_epoch = math.ceil(len(train) / settings["batch_size"])
    steps = math.ceil(per_epoch / accumulation) * epochs
    scheduler = get_linear_schedule_with_warmup(optimizer, int(steps * settings["warmup_ratio"]), steps)

    adapter_dir = output_dir / "adapter"
    log = {"config": config, "device": device, "epochs": [], "steps": []}
    if initial_adapter is not None:
        log["initial_adapter"] = str(initial_adapter)
    best, best_weights, step, started = math.inf, None, 0, time.time()
    model.train()
    progress = tqdm(total=per_epoch * epochs, unit="batch", dynamic_ncols=True, smoothing=0.05)
    for epoch in range(1, epochs + 1):
        progress.set_description(f"epoch {epoch}/{epochs}")
        running = []
        epoch_loss_sum = 0.0
        for i, batch in enumerate(batches(train, settings["batch_size"], True, rng), start=1):
            group_start = ((i - 1) // accumulation) * accumulation
            group_size = min(accumulation, per_epoch - group_start)
            loss = loss_of(torch, model, batch, pad_id, device)
            (loss / group_size).backward()
            batch_loss = loss.item()
            running.append(batch_loss)
            epoch_loss_sum += batch_loss * len(batch)  # same weighting as evaluate_loss
            if i % accumulation == 0 or i == per_epoch:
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
        train_loss = epoch_loss_sum / len(train)
        val_loss = evaluate_loss(torch, model, val, settings["batch_size"], pad_id, device)
        log["epochs"].append({"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss})
        if val_loss < best:
            best = val_loss
            log["best_epoch"] = epoch
            best_weights = {
                name: weight.detach().to("cpu", copy=True)
                for name, weight in get_peft_model_state_dict(model).items()
            }
        tqdm.write(f"epoch {epoch}: training loss {train_loss:.4f}, validation loss {val_loss:.4f}")
    progress.close()

    if best_weights is None:
        raise RuntimeError("Training produced no finite validation loss.")
    set_peft_model_state_dict(model, best_weights)
    model.save_pretrained(adapter_dir, save_embedding_layers=False)
    base_config.save_pretrained(output_dir / "base_config")
    tokenizer.save_pretrained(output_dir / "base_config")
    log["minutes"] = (time.time() - started) / 60
    log["best_val_loss"] = best
    (output_dir / "training_log.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    plot_path = output_dir / "loss_by_epoch.png"
    save_loss_plot(log["epochs"], log["best_epoch"], plot_path)
    print(f"Done in {log['minutes']:.1f} min. Adapter: {adapter_dir}", flush=True)
    print(f"Loss plot: {plot_path} (best validation at epoch {log['best_epoch']})", flush=True)


if __name__ == "__main__":
    main()
