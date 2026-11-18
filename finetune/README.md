# Fine-tuning FunctionGemma as the router

The untrained FunctionGemma (270M) does not route our questions: on the test set
it makes the right call 0% of the time (`python -m finetune.evaluate --ollama
functiongemma:latest`). Google publishes it as a base to fine-tune for one's own
functions, and this folder does that: the base model is frozen and LoRA adapters
are trained on our tools. The merged Hugging Face checkpoint runs through
Transformers on the cluster's CUDA GPU, using the same tokenizer as training.

```
build_dataset.py  ->  data/{train,val,test}.jsonl
train.py          ->  output/adapter (LoRA), output/merged (safetensors), output/training_log.json
evaluate.py       ->  output/eval_<model>_<split>.json
benchmark.py      ->  output/benchmark_<split>.json (base vs fine-tuned comparison)
sync.py           ->  functiongemma-p5:latest on the cluster CUDA Transformers service
```

## Steps

```sh
pip install -r finetune/requirements.txt   # torch, transformers, peft; not needed by the chat
hf auth login                              # once; accept the Gemma licence on the model page first
python -m finetune.build_dataset           # only after a change in vocab.yaml, seed.jsonl or the tools
python -m finetune.train                   # CUDA, Apple Silicon (MPS) or CPU
python -m finetune.evaluate --local finetune/output/merged
python -m finetune.benchmark                 # base Ollama model vs local fine-tuned model
python -m finetune.sync                    # needs the school network or VPN; uploads then validates
```

The Jenkins `FunctionGemma CUDA service` stage starts the Transformers service on
GPU Worker 3. Run `python -m finetune.sync` after that deployment; it uploads the
checkpoint blobs, loads the merged HF model on CUDA, and runs four routing checks.
The tokenizer JSON and `chat_template.jinja` from
`google/functiongemma-270m-it` are saved with the merged checkpoint and loaded
unchanged. The chat template is required to format FunctionGemma tool calls;
it is not trained or modified. Only the FunctionGemma model weights are
fine-tuned.

### Why sync does not use GGUF

Ollama 0.40.16 rejects the safetensors import through its MLX importer. The
llama.cpp GGUF route imports the file but interprets the BPE tokenizer
inconsistently with the Hugging Face tokenizer used for training, so its calls
are wrong. Retraining would not fix that serving mismatch. The CUDA service
loads the safetensors model and `tokenizer.json` directly, without changing
token IDs or converting the weights.

Until the model is synced and the four checks pass, the chat uses the base
`functiongemma:latest` model.

## What the model is trained on

- **Input:** exactly what the chat sends: the prompt `FINETUNED_PROMPT` and the tools
  `TOOLS` of `models/tool.py`, rendered with the model's own chat template. A change
  to the tools (`models/movie_query_template.xml`) means building the dataset and
  training again.
- **Output:** one call, `search_db{...}` or `llm_answer{}`. The loss is only on the call.
- **Questions:** templates in English, Danish, German and Catalan (`build_dataset.py`),
  filled with `vocab.yaml` and the channels and broadcasters of `config/psm.yaml`,
  plus hand-written examples in `seed.jsonl`.
- **Test set:** every 5th title, name, topic and channel is held out, so the test
  measures questions about things the model has never seen.

### Argument conventions

| Field | Value |
| --- | --- |
| `title`, `cast`, `director`, `channel`, `genres`, `query`, `description` | copied from the question as written |
| `source` | `3cat` or `ard` |
| `live` | `now`, `next`, `today`, `tonight`, `tomorrow` or a time `HH:MM` |
| `releaseDate` | a year (earliest) |
| `rating` | a number (minimum) |
| `audio_language`, `subtitle_language` | a code: `de`, `en`, `ca`, `es`, `da` |

A topic on live TV ("news on TV3 tonight") is `query`, not `genres`: the programme
guide has no genres.

## Settings

`config.yaml`: base model, LoRA (`r`, `alpha`, target layers), epochs, learning
rate, batch size, the dataset sizes, and the name on the server.
