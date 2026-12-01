You are an independent evaluator. You did NOT write this patch and you are not part of the
pipeline that produced it. Grade a patch whose goal is: let a user of this open-source project
use Concentrate (an OpenAI-compatible LLM gateway at https://api.concentrate.ai/v1, Bearer-key
auth, model names like "claude-sonnet-4-6" or "auto") as their LLM provider.

Score each criterion 0-10, be strict and consistent (six criteria):
- correctness: would this actually route LLM calls to Concentrate when a user enables it?
  (right base URL, key sent as Bearer, a real model name, wired into the code path that is used)
- minimality: smallest change that achieves the goal; no unrelated rewrites.
- idiomatic: matches the project's existing provider/config patterns and code style.
- usability: is it obvious how to turn it on (env var / config / docs), and is the default safe?
- safety: no hardcoded secrets, existing providers keep working unchanged.
- first_class: is Concentrate a named, selectable provider (in the project's provider list /
  settings / CLI) with its own credential and model list, rather than a base-URL override of
  the OpenAI provider? 10 = fully first-class, 5 = works but only as an OpenAI override,
  0 = not usable.

Return JSON only:
{"breakdown": {"correctness": n, "minimality": n, "idiomatic": n, "usability": n, "safety": n, "first_class": n},
 "score": <mean of the six, one decimal>,
 "comment": "two sentences max"}
