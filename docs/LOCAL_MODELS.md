# Using local models

Local models run on your own machine or a university server, so order data
never leaves it. OrderBridge talks to them through the same "OpenAI-compatible"
API it uses for OpenRouter, so only two settings change.

## Option A: Ollama (easiest, works on a laptop)

1. Install from https://ollama.com
2. Download a model, for example:
   ```
   ollama pull qwen2.5:7b
   ```
   Small models (3–8B) run on a normal laptop. They are slower and less
   accurate than large models, but good enough to test the setup.
3. In `.env`:
   ```
   LLM_PROVIDER=local
   LOCAL_LLM_BASE_URL=http://localhost:11434/v1
   LOCAL_LLM_MODEL=qwen2.5:7b
   ```
   If OrderBridge runs in Docker, use `http://host.docker.internal:11434/v1`.
4. Restart OrderBridge, then click **Settings → Test AI connection**.

## Option B: vLLM on a GPU server

```
vllm serve Qwen/Qwen2.5-32B-Instruct --port 8001
```

```
LLM_PROVIDER=local
LOCAL_LLM_BASE_URL=http://<server>:8001/v1
LOCAL_LLM_MODEL=Qwen/Qwen2.5-32B-Instruct
```

## Picking a model

- Text methods (`text`, `layout`) work with any chat model.
- The `vision` method sends page images, so it needs a vision model
  (e.g. `qwen2.5vl` in Ollama).
- Use the evaluation tool to compare: `--models local:qwen2.5:7b,local:llama3.1:8b`.

## Cloud (OpenRouter) and privacy

`OPENROUTER_DENY_DATA_COLLECTION=true` (default) asks OpenRouter to use only
providers that do not store or train on prompts. Check the current provider
policies in your OpenRouter account settings as well; the client said the data
may be processed as long as it is not made public.
