# Fine-tuning FunctionGemma

From the repository root, after setup, run:

```sh
python -m finetune.build_dataset
python -m finetune.train
python -m finetune.sync --llama-cpp /path/to/llama.cpp
```

- Use Python 3.12 and install `finetune/requirements.txt` in the project environment. Install the PyTorch 2.13.0 build for your hardware if you need CUDA.
- Accept the [FunctionGemma license](https://huggingface.co/google/functiongemma-270m-it) and run `hf auth login`.
- Check out [llama.cpp b10566](https://github.com/ggml-org/llama.cpp/releases/tag/b10566) and add its `llama-export-lora` executable to PATH. Use the same release for the checkout and executable. The CMake target is `llama-export-lora`.
- Connect to the school network or VPN for publishing. The script uses `config/llm.yaml` or the `OLLAMA_HOST` environment variable.

The first command rebuilds the fixed-seed splits in `finetune/data/`. Do this before training. The dataset uses the application's tool schema and includes English, Danish, German and Catalan queries. Catalogue examples combine source, audio language and duration without a live argument. Live guide examples include audio where the guide supplies it. Duration limits are inclusive, in whole minutes, and checked against metadata stored in seconds.

Training uses the pinned base revision and the LoRA settings in `finetune/config.yaml`. It saves the adapter with the best validation loss to `finetune/output/adapter/`.

Sync merges that adapter with [Ollama's full-precision FunctionGemma GGUF](https://ollama.com/library/functiongemma:270m-it-fp16) and restores the BPE tokenizer used in training. For existing adapters, sync gets the tokenizer from the pinned Hugging Face revision if it is missing from `finetune/output/base_config/`. It checks exact tool calls on a temporary model before publishing to the tag in `config/decision.yaml`. Jenkins serves the model on its existing Ollama instance. The chat selects it at startup. If an earlier Jenkins build started `ebu-functiongemma-router`, stop that container after the updated chat is serving the Ollama model.

## Evaluation and benchmark

```sh
python -m finetune.evaluate --local finetune/output/adapter
python -m finetune.evaluate
python -m finetune.benchmark
```

Evaluation reports tool choice, exact calls and argument F1 by intent and language. The benchmark compares the configured baseline and fine-tuned models on the same questions, with the same prompt and tools. Both default to the test split and save results under `finetune/output/`.


### Paired Danish/English router audit

```sh
python -m finetune.evaluate --cases eval/cases/functiongemma_bilingual_v1.json --repeats 3
```

This runs 25 bilingual pairs against the installed model, capturing raw output
and the production rules from the same inference. Reports include every question,
structured requirement errors, paired-language correctness, stability and timing.
Free-text meaning needs explicit review. These are diagnostic cases, not a
certified held-out benchmark. See `docs/FUNCTIONGEMMA_AUDIT.md` for definitions,
reproduction details, review commands and the existing UI's Router panel.
