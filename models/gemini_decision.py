"""Google Decisions routing with structured search arguments from Gemini."""

import json
import os

import requests

from eval.tracing import operation, record_usage
from models.decision import DecisionModel
from models.output_errors import ModelOutputError
from models.tool import LLM_ANSWER, SEARCH_DB, SEARCH_TOOL, TOOL_NAMES

DECISION_MODEL = "gemini-decision-1"
EXTRACTION_MODEL = "gemini-4-hydrogen"
BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
SEARCH_PARAMETERS = SEARCH_TOOL["function"]["parameters"]


class GeminiDecisionModel(DecisionModel):
    def __init__(self):
        super().__init__(model=DECISION_MODEL)

    def _ensure_model(self, fallback):
        self.api_key = os.getenv("GEMINI_API_KEY")
        if not self.api_key:
            raise ValueError("Set GEMINI_API_KEY to run the Gemini benchmark.")

    def _request(self, endpoint, model, payload, usage_field, token_fields):
        with operation("call", "Google Gemini API", model=model) as event:
            try:
                response = requests.post(f"{BASE_URL}/{endpoint}", json=payload,
                                         headers={"x-goog-api-key": self.api_key},
                                         timeout=(10, 90), allow_redirects=False)
            except requests.RequestException as error:
                # Do not include headers or provider response bodies in traces.
                raise ModelOutputError("gemini_api_error", model, type(error).__name__) from None
            if response.status_code != 200:
                raise ModelOutputError("gemini_api_error", model, f"Google returned HTTP {response.status_code}.")
            try:
                result = response.json()
            except ValueError:
                raise ModelOutputError("gemini_api_error", model, "Google returned invalid JSON.") from None
            usage = result.get(usage_field) or {}
            output_tokens = usage.get(token_fields[1])
            if isinstance(output_tokens, int):
                output_tokens += usage.get("thoughtsTokenCount") or 0
            record_usage(event, {"prompt_eval_count": usage.get(token_fields[0]),
                                 "eval_count": output_tokens})
            return result

    def _classify(self, query):
        payload = {
            "model": self.model,
            "input": query,
            "questions": {"route": {
                "type": "choice",
                "instructions": "Choose the route for this request to a European TV catalogue assistant.",
                "criteria": {
                    SEARCH_DB: "Find, recommend, or check availability of a programme, film, series, "
                               "or live broadcast in the catalogue, including new searches in follow-ups.",
                    LLM_ANSWER: "Reply directly to small talk, general questions, explanations of earlier "
                                "results, or questions answerable from results already in the conversation.",
                },
            }},
        }
        response = self._request("decisions", self.model, payload, "usage",
                                 ("total_input_tokens", "total_output_tokens"))
        return (response.get("answers") or {}).get("route") or {}

    def _extract(self, query):
        payload = {
            "systemInstruction": {"parts": [{"text": self.system_prompt + "\nThe route is already search_db. "
                                             "Return only its argument object using the provided schema. "
                                             "Include every explicit search constraint with a matching field, "
                                             "including max_duration_minutes for an explicit runtime limit."}]},
            "contents": [{"parts": [{"text": query}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseJsonSchema": SEARCH_PARAMETERS,
            },
        }
        response = self._request(f"models/{EXTRACTION_MODEL}:generateContent", EXTRACTION_MODEL, payload,
                                 "usageMetadata", ("promptTokenCount", "candidatesTokenCount"))
        candidate = (response.get("candidates") or [{}])[0]
        parts = (candidate.get("content") or {}).get("parts", [])
        return "".join(part.get("text", "") for part in parts if not part.get("thought"))

    def warm_up(self):
        question = "Find documentaries about rowing."
        if self._classify(question).get("choice") not in TOOL_NAMES:
            raise ValueError("Gemini Decision 1 returned no valid route during preflight.")
        if not self._extract(question):
            raise ValueError("Gemini returned no search arguments during preflight.")

    def _generate(self, query):
        self._last_response.output = {}
        classification = self._classify(query)
        name = classification.get("choice")
        self._last_response.output = {"choice": name, "confidence": classification.get("confidence"),
                                      "probabilities": classification.get("probabilities")}
        arguments = self._extract(query) if name == SEARCH_DB else "{}"
        return json.dumps({"tool": name, "arguments": arguments}, ensure_ascii=False)

    @classmethod
    def _parse(cls, text, *, finetuned=False):
        output = json.loads(text)
        name = output["tool"]
        if name not in TOOL_NAMES:
            return None
        try:
            arguments = json.loads(output["arguments"])
        except ValueError:
            return None
        if not isinstance(arguments, dict):
            return None
        args = {key: str(value).strip() for key, value in arguments.items()
                if key in SEARCH_PARAMETERS["properties"] and type(value) in (str, int, float)
                and str(value).strip()}
        return cls._route_from_arguments(name, args, finetuned=finetuned)
