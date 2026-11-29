"""Explicit Gemini/LiteLLM routing and per-run generation usage. No fallbacks."""

from contextlib import contextmanager
from contextvars import ContextVar
from types import SimpleNamespace

import os

from . import config  # Load the project environment once; do not change frozen config.py.

_usage = ContextVar('faithfulmed_generation_usage', default=None)


@contextmanager
def capture_usage():
    rows = []
    token = _usage.set(rows)
    try:
        yield rows
    finally:
        _usage.reset(token)


def usage_counts(value):
    prompt = getattr(value, 'prompt_token_count', None) if value else None
    total = getattr(value, 'total_token_count', None) if value else None
    output = getattr(value, 'candidates_token_count', None) if value else None
    # Gemini total includes reasoning tokens; candidate text alone undercounts output cost.
    if prompt is not None and total is not None:
        output = total - prompt if total >= prompt else None
    return {'prompt_tokens': prompt, 'output_tokens': output, 'total_tokens': total}


def record_usage(response, model):
    rows = _usage.get()
    if rows is not None:
        rows.append({'model': model, **usage_counts(getattr(response, 'usage_metadata', None))})


class GenerationClient:
    def __init__(self, client=None):
        self.client = client
        self.models = self

    def generate_content(self, *, model, contents, config):
        try:
            if not model.startswith('litellm:'):
                response = self.client.models.generate_content(model=model, contents=contents, config=config)
            else:
                import litellm
                settings = config if isinstance(config, dict) else config.model_dump(exclude_none=True)
                schema = config.get('response_schema') if isinstance(config, dict) else config.response_schema
                args = dict(model=model.removeprefix('litellm:'), temperature=settings.get('temperature', 0),
                            timeout=60, num_retries=0, messages=[
                                {'role': 'system', 'content': settings.get('system_instruction') or ''},
                                {'role': 'user', 'content': contents}])
                if schema:
                    schema = schema.model_json_schema() if hasattr(schema, 'model_json_schema') else schema
                    args['response_format'] = {'type': 'json_schema', 'json_schema': {
                        'name': 'faithfulmed', 'strict': True, 'schema': schema}}
                if settings.get('max_output_tokens'):
                    args['max_tokens'] = settings['max_output_tokens']
                result = litellm.completion(**args)
                choice = result.choices[0]
                counts = result.usage
                response = SimpleNamespace(text=choice.message.content,
                    candidates=[SimpleNamespace(finish_reason='STOP' if choice.finish_reason == 'stop' else choice.finish_reason)],
                    usage_metadata=SimpleNamespace(prompt_token_count=getattr(counts, 'prompt_tokens', None),
                        candidates_token_count=getattr(counts, 'completion_tokens', None),
                        total_token_count=getattr(counts, 'total_tokens', None)))
        except Exception:
            record_usage(SimpleNamespace(usage_metadata=None), model)
            raise
        record_usage(response, model)
        return response


@contextmanager
def model_client(model=None):
    if model and model.startswith('litellm:'):
        yield GenerationClient()
    else:
        from google import genai
        from google.genai import types
        key = os.environ.get('GEMINI_API_KEY') or os.environ.get('GOOGLE_API_KEY')
        if not key:
            raise ValueError('Set GEMINI_API_KEY in the ignored root .env file.')
        with genai.Client(api_key=key, http_options=types.HttpOptions(timeout=60000,
                retry_options=types.HttpRetryOptions(attempts=1))) as client:
            yield GenerationClient(client)


def adk_model(model):
    if model.startswith('litellm:'):
        from google.adk.models.lite_llm import LiteLlm
        return LiteLlm(model=model.removeprefix('litellm:'), timeout=60, num_retries=0)
    return model


def summarize_usage(rows, extractor_events=()):
    """Include every generation call; missing provider fields remain unknown."""
    values = list(rows)
    for event in extractor_events:
        usage = getattr(event, 'usage_metadata', None)
        if usage is not None:
            values.append(usage_counts(usage))
    if not values:
        return None
    keys = ('prompt_tokens', 'output_tokens', 'total_tokens')
    return {'scope': 'all captured generation calls; excludes retrieval embeddings and unavailable failed-call usage',
            'calls': len(values), 'complete': all(v.get(k) is not None for v in values for k in keys),
            **{k: sum(v[k] for v in values) if all(v.get(k) is not None for v in values) else None
               for k in keys}}
