#!/usr/bin/env python3
"""Reply-form ablation for the VLM screening (M2-VLM01, #93; owner decision 2026-12-06).

All three checkpoints failed screening in every v1 form. Before a new form is designed, this
varies one part of the v1 ``json`` form at a time on the **pilot pairs only** (never the
owner-checked review pairs), so the review set is not used to tune the form:

- ``a0``: v1 ``json`` as screened: crop and context, the six-field instruction, the pinned
  reply prefix ``{"person": "``, the ``}`` stop string;
- ``a_crop``: (a) the crop alone, the instruction reworded for one image;
- ``b_noprefix``: (b) no reply prefix;
- ``c_short``: (c) the short question instead of the six-field instruction (no schema);
- ``c_short_crop``: (c) the short question on the crop alone;
- ``d_descfirst``: (d) no prefix, and the instruction asks for ``description`` first;
- ``d_twoturn``: (d) two turns: a free one-sentence description, then the fields as JSON;
- ``e_nostop``: no ``}`` stop string (generation ends at the end of the turn);
- ``f_slices`` (MiniCPM-V only): the short question on the crop alone with the checkpoint's
  default slicing, as in the owner's diagnostic; more image tokens than the pinned bound.

Extra variants (``--variants``) combine factors once the single-factor results are known.

Labels: ``--labels`` gives person and support per pilot pair, drafted from the images by an
agent (no model output); they are ablation aids, not owner-checked references. Each reply is
parsed with the strict v1 rule; ``person`` is also read from the raw text so that a reply
that breaks the format still shows whether the model saw the person.

Also checks that ARGUS's prompt assembly (text and image placeholders through the chat
template, then the processor) gives the same token IDs as the processor's own
``apply_chat_template`` with the two images attached.

    uv run --frozen python experiments/evaluation/vlm_form_ablation.py \\
        --config config/vlm/minicpm-v4.6-json-v1.json --pairs data/vlm/pairs/dev-pilot-v1 \\
        --labels data/vlm/pairs/dev-pilot-v1/ablation-labels.jsonl --out data/vlm/ablation-minicpm
"""

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PERSON_RE = re.compile(r'"?person"?\s*:\s*"?\s*(yes|no|unclear)\b', re.IGNORECASE)
FIRST_WORD_RE = re.compile(r"^\W*(yes|no|unclear)\b", re.IGNORECASE)
SHORT = (
    "Is there a person in Image 1? Answer yes or no, then describe what you see in Image 1 "
    "in one sentence."
)

TURN1_FIRST = (
    "Is there a person in Image 1? Answer yes, no or unclear first, then describe what you see "
    "in Image 1 in one short sentence."
)
TURN1 = (
    "Is there a person in Image 1? Start your reply with yes, no or unclear, then describe what "
    "you see in Image 1 in one short sentence."
)
TURN2 = (
    "Now answer as one JSON object with exactly these keys, using only the listed words and "
    "never repeating one:\n"
    '- "support": what the person is on: "roof", "ground", "water", "other" or "unclear"; '
    '"none" if there is no person.\n'
    '- "landmarks": a list of at most 4 of "building", "roof", "tree", "water", "awning", '
    '"road", "vehicle", "boat", "debris" that you see in Image 2; [] if none.\n'
    '- "conditions": a list of at most 3 of "flooding", "dark", "shadow", "occlusion", "blur" '
    "that you see; [] if none.\n"
    '- "uncertain": a list of at most 3 of "small", "partly_hidden", "not_person", "surface", '
    '"view" that make you unsure; [] if you are sure.\n'
    '- "description": your sentence about Image 1. Do not guess identity, injuries or water '
    "depth."
)


def v1_parts(json_prompt: str) -> tuple[str, list[str]]:
    """``(intro line, key bullet lines)`` of the v1 json prompt's instruction."""

    instruction = json_prompt.split("<image:context>", 1)[1].split("\n", 2)[2]
    lines = instruction.strip().splitlines()
    return lines[0], lines[1:]


def build_variants(json_prompt: str) -> dict:
    intro, bullets = v1_parts(json_prompt)
    header2 = (
        "Image 1: a close-up crop around a possible person, seen from a drone.\n"
        "<image:context>\n"
        "Image 2: the whole drone view. The yellow square marks where Image 1 was cut from.\n"
    )
    crop_bullets = [b.replace("in Image 2", "in Image 1") for b in bullets]
    header1 = "Image 1: a close-up crop around a possible person, seen from a drone.\n"
    desc = [b for b in bullets if b.startswith('- "description"')]
    rest = [b for b in bullets if not b.startswith('- "description"')]
    full = "\n".join([intro, *bullets])
    prefix, stop = ' {"person": "', ["}"]
    return {
        "a0": dict(images=2, text=header2 + full, prefix=prefix, stop=stop, limit=160),
        "a_crop": dict(
            images=1,
            text=header1 + "\n".join([intro, *crop_bullets]),
            prefix=prefix,
            stop=stop,
            limit=160,
        ),
        "b_noprefix": dict(images=2, text=header2 + full, prefix="", stop=stop, limit=160),
        "c_short": dict(images=2, text=header2 + SHORT, prefix="", stop=[], limit=60, short=1),
        "c_short_crop": dict(images=1, text=header1 + SHORT, prefix="", stop=[], limit=60, short=1),
        "d_descfirst": dict(
            images=2,
            text=header2
            + "\n".join([intro.replace("keys:", "keys, in this order:"), *desc, *rest]),
            prefix="",
            stop=stop,
            limit=160,
        ),
        "d_twoturn": dict(
            images=2,
            text=header2 + "Describe what you see in Image 1 in one sentence.",
            second="Now give your answer as one JSON object with these keys:\n"
            + "\n".join(bullets).replace(
                "one short sentence.", "the sentence you just wrote, unchanged."
            ),
            prefix="",
            stop=[],
            limit=160,
        ),
        "e_nostop": dict(images=2, text=header2 + full, prefix=prefix, stop=[], limit=160),
        "f_slices": dict(
            images=1, text=header1 + SHORT, prefix="", stop=[], limit=60, short=1, slices=1
        ),
        # the two-step form, built from the results above (v2 candidates)
        "h_twostep_first": dict(
            images=2,
            text=header2 + TURN1_FIRST,
            second=TURN2,
            prefix="",
            stop=[],
            limit=160,
            twostep=1,
        ),
        "h_twostep": dict(
            images=2,
            text=header2 + TURN1,
            second=TURN2,
            prefix="",
            stop=[],
            limit=160,
            twostep=1,
        ),
        "h_twostep_crop": dict(
            images=1,
            text=header1 + TURN1_FIRST,
            second=TURN2.replace("in Image 2", "in Image 1"),
            prefix="",
            stop=[],
            limit=160,
            twostep=1,
        ),
    }


def messages(text: str, n_images: int) -> list[dict]:
    """The user turn as ARGUS builds it: text and image placeholders in prompt order."""

    from argus_vlm.model import chat_messages

    if n_images == 2:
        return chat_messages("<image:crop>\n" + text)
    return [
        {"role": "user", "content": [{"type": "image"}, {"type": "text", "text": text.strip()}]}
    ]


class Asker:
    def __init__(self, model):
        self.m = model
        self.torch = model._torch

    def generate(self, chat: list[dict], images, prefix: str, stop: list[str], limit: int):
        proc = self.m.processor
        text = proc.apply_chat_template(chat, add_generation_prompt=True) + prefix
        inputs = proc(text=text, images=[images], return_tensors="pt").to(self.m.device)
        if "pixel_values" in inputs:
            inputs["pixel_values"] = inputs["pixel_values"].to(self.m.model.dtype)
        n = int(inputs["input_ids"].shape[1])
        start = time.perf_counter()
        with self.torch.inference_mode():
            out = self.m.model.generate(
                **inputs,
                do_sample=False,
                num_beams=1,
                max_new_tokens=limit,
                stop_strings=stop or None,
                tokenizer=proc.tokenizer,
            )
        self.m._sync()
        ms = (time.perf_counter() - start) * 1e3
        new = out[0, n:]
        return proc.decode(new, skip_special_tokens=True), n, int(new.shape[0]), ms


def token_check(model, crop, context) -> dict:
    """ARGUS's assembly vs the processor's own chat template with the images attached."""

    from argus_vlm.config import load_prompt
    from argus_vlm.model import chat_messages

    proc = model.processor
    prompt = load_prompt(model.config, ROOT / "config" / "vlm" / "x.json")
    chat = chat_messages(prompt)
    ours = proc(
        text=proc.apply_chat_template(chat, add_generation_prompt=True),
        images=[[crop, context]],
        return_tensors="pt",
    )["input_ids"][0].tolist()
    attached = json.loads(json.dumps(chat))
    imgs = iter([crop, context])
    for part in attached[0]["content"]:
        if part["type"] == "image":
            part["image"] = next(imgs)
    ref = proc.apply_chat_template(
        attached, add_generation_prompt=True, tokenize=True, return_dict=True, return_tensors="pt"
    )["input_ids"][0].tolist()
    text = proc.apply_chat_template(chat, add_generation_prompt=True)
    return {
        "identical": ours == ref,
        "tokens_ours": len(ours),
        "tokens_reference": len(ref),
        "template_text": text,
    }


def person_of(reply: str, short: bool) -> str | None:
    match = (FIRST_WORD_RE if short else PERSON_RE).search(reply)
    return match.group(1).lower() if match else None


def run_variant(asker, name, spec, pairs, labels, images_dir) -> dict:
    from argus_vlm.description import parse_reply
    from PIL import Image

    proc = asker.m.processor
    if spec.get("slices"):
        saved = (proc.image_processor.slice_mode, proc.slice_mode)
        proc.image_processor.slice_mode = proc.slice_mode = True
    rows = []
    try:
        for pair in pairs:
            crop = Image.open(images_dir / pair["crop"]["path"]).convert("RGB")
            context = Image.open(images_dir / pair["context"]["path"]).convert("RGB")
            imgs = [crop, context][: spec["images"]]
            chat = messages(spec["text"], spec["images"])
            reply, n_prompt, n_new, ms = asker.generate(
                chat, imgs, spec["prefix"], spec["stop"], spec["limit"]
            )
            if "second" in spec:
                chat = chat + [
                    {"role": "assistant", "content": [{"type": "text", "text": reply.strip()}]},
                    {"role": "user", "content": [{"type": "text", "text": spec["second"]}]},
                ]
                first = reply
                reply, n2, n_new2, ms2 = asker.generate(chat, imgs, "", [], spec["limit"])
                n_prompt, n_new, ms = n_prompt + n2, n_new + n_new2, ms + ms2
                reply_full = f"[turn 1] {first.strip()}\n[turn 2] {reply}"
            else:
                reply = spec["prefix"] + reply
                reply_full = reply
            label = labels[pair["pair_id"]]
            short = bool(spec.get("short"))
            if spec.get("twostep"):
                from argus_vlm.description import two_step_reply

                joined = two_step_reply(first, reply)
                parsed = parse_reply(joined, "person-line-then-json")
                person_raw = person_of(first, True)
                reply_full += f"\n[parsed as] {joined}"
            else:
                parsed = None if short else parse_reply(reply)
                person_raw = person_of(reply, short)
            rows.append(
                {
                    "pair_id": pair["pair_id"],
                    "reply": reply_full,
                    "schema_valid": None if short else parsed.valid,
                    "schema_error": None if short else parsed.error,
                    "person_raw": person_raw,
                    "person_ok": person_raw == label["person"],
                    "support_ok": bool(parsed and parsed.valid)
                    and parsed.description.support == label["support"],
                    "prompt_tokens": n_prompt,
                    "generated_tokens": n_new,
                    "ms": round(ms, 1),
                }
            )
    finally:
        if spec.get("slices"):
            proc.image_processor.slice_mode, proc.slice_mode = saved
    n = len(rows)
    yes_pairs = [r for r in rows if labels[r["pair_id"]]["person"] == "yes"]
    no_pairs = [r for r in rows if labels[r["pair_id"]]["person"] == "no"]
    return {
        "variant": name,
        "pairs": n,
        "schema_valid": None if spec.get("short") else sum(bool(r["schema_valid"]) for r in rows),
        "person_ok_raw": sum(r["person_ok"] for r in rows),
        "person_yes_found": sum(r["person_raw"] == "yes" for r in yes_pairs),
        "person_yes_pairs": len(yes_pairs),
        "person_no_correct": sum(r["person_raw"] == "no" for r in no_pairs),
        "person_no_pairs": len(no_pairs),
        "support_ok": sum(r["support_ok"] for r in rows),
        "errors": sorted({(r["schema_error"] or "")[:60] for r in rows if r["schema_error"]}),
        "prompt_tokens_p50": statistics.median(r["prompt_tokens"] for r in rows),
        "generated_tokens_p50": statistics.median(r["generated_tokens"] for r in rows),
        "ms_p50": round(statistics.median(r["ms"] for r in rows), 1),
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--config", type=Path, required=True, help="the checkpoint's json-v1 config"
    )
    parser.add_argument("--pairs", type=Path, required=True)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--variants",
        default="a0,a_crop,b_noprefix,c_short,c_short_crop,d_descfirst,d_twoturn,e_nostop,f_slices",
    )
    parser.add_argument("--weights", type=Path)
    args = parser.parse_args(argv)

    from argus_vlm.cli import default_weights
    from argus_vlm.config import load_config, load_prompt
    from argus_vlm.model import TransformersVlmModel
    from argus_vlm.pairs import refuse_sealed
    from PIL import Image

    manifest = json.loads((args.pairs / "pairs-manifest.json").read_text())
    if manifest.get("kind") != "pilot":
        raise SystemExit(
            f"{args.pairs} is not a pilot set: the form is never tuned on review pairs"
        )
    refuse_sealed([str(args.pairs), str(args.out)])
    config = load_config(args.config)
    if config.output.strategy != "single":
        raise SystemExit("use the checkpoint's json-v1 config")
    prompt = load_prompt(config, args.config)
    model = TransformersVlmModel(config, args.weights or default_weights(config), prompt)
    model.warm_up()
    pairs = [json.loads(line) for line in (args.pairs / "pairs.jsonl").read_text().splitlines()]
    labels = {
        r["pair_id"]: r
        for r in (json.loads(line) for line in args.labels.read_text().splitlines() if line)
    }
    variants = build_variants(prompt)
    minicpm = "MiniCPM" in config.model.architecture
    chosen = [v for v in args.variants.split(",") if v and (minicpm or v != "f_slices")]
    first = pairs[0]
    check = token_check(
        model,
        Image.open(args.pairs / first["crop"]["path"]).convert("RGB"),
        Image.open(args.pairs / first["context"]["path"]).convert("RGB"),
    )
    asker = Asker(model)
    args.out.mkdir(parents=True, exist_ok=True)
    results = []
    for name in chosen:
        result = run_variant(asker, name, variants[name], pairs, labels, args.pairs)
        results.append(result)
        print(
            f"{name:26} valid {result['schema_valid']} person {result['person_ok_raw']}/"
            f"{result['pairs']} support {result['support_ok']} ms {result['ms_p50']}",
            file=sys.stderr,
            flush=True,
        )
    report = {
        "config_id": config.config_id,
        "pairs": str(args.pairs),
        "labels": str(args.labels),
        "token_check": check,
        "variants": {name: variants[name] for name in chosen},
        "results": results,
        "model": model.describe(),
    }
    tag = "-".join(chosen) if len(chosen) <= 3 else "all"
    (args.out / f"ablation-{tag}.json").write_text(json.dumps(report, indent=1) + "\n")
    print(
        json.dumps(
            {
                "token_check": {k: v for k, v in check.items() if k != "template_text"},
                "results": [{k: v for k, v in r.items() if k != "rows"} for r in results],
            },
            indent=1,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
