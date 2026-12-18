"""Optional local QLoRA runner for the measured student model.

This module is intentionally not imported by the production backend. It requires
an explicit local benchmark result and keeps checkpoints outside the repository.
"""
from __future__ import annotations

import argparse
import json
import platform
import random
from pathlib import Path
from typing import Any

DEFAULT_MODEL = "Qwen/Qwen2.5-3B-Instruct"


def require_benchmarked_model(model_id: str, benchmark_path: str | Path) -> dict[str, Any]:
    benchmark = json.loads(Path(benchmark_path).read_text(encoding="utf-8"))
    if benchmark.get("model_id") != model_id or benchmark.get("approved") is not True:
        raise RuntimeError("model requires an explicit approved local benchmark")
    if benchmark.get("quantization") != "4bit":
        raise RuntimeError("student training requires a 4-bit benchmark")
    return benchmark


def _proposal(record: dict[str, Any]) -> dict[str, Any]:
    payload = record.get("proposal_payload") or {}
    return payload.get("teacher_proposal") or {}


def format_training_example(request_text: str, proposal: dict[str, Any]) -> str:
    target = json.dumps(proposal, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return f"User: {request_text}\nAssistant: {target}"


def load_training_examples(shard_paths: list[str | Path]) -> list[dict[str, str]]:
    """Load replay records before current records to prevent shard forgetting."""
    examples: list[dict[str, str]] = []
    for shard_path in shard_paths:
        payload = json.loads(Path(shard_path).read_text(encoding="utf-8"))
        for record in [*(payload.get("replay") or []), *(payload.get("records") or [])]:
            request = (record.get("request_payload") or {}).get("request_text", "")
            examples.append({"text": format_training_example(str(request), _proposal(record))})
    return examples


def training_metadata(model_id: str, seed: int, shard_manifest: dict[str, Any], benchmark: dict[str, Any]) -> dict[str, Any]:
    return {
        "base_model": model_id,
        "quantization": "4bit",
        "method": "QLoRA",
        "seed": seed,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "shard_manifest_sha256": shard_manifest.get("dataset_sha256"),
        "benchmark": benchmark,
    }


def train_qlora(
    model_id: str,
    shard_manifest: dict[str, Any],
    benchmark_path: str | Path,
    output_dir: str | Path,
    *,
    seed: int = 42,
    resume_from_checkpoint: str | None = None,
) -> dict[str, Any]:
    """Run benchmark-gated 4-bit LoRA training with resumable checkpoints."""
    benchmark = require_benchmarked_model(model_id, benchmark_path)
    random.seed(seed)
    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    metadata = training_metadata(model_id, seed, shard_manifest, benchmark)
    metadata["resume_from_checkpoint"] = resume_from_checkpoint
    try:
        import torch
        from datasets import Dataset
        from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
        from transformers import (
            AutoModelForCausalLM,
            AutoTokenizer,
            BitsAndBytesConfig,
            DataCollatorForLanguageModeling,
            Trainer,
            TrainingArguments,
            set_seed,
        )
    except ImportError as exc:
        raise RuntimeError(
            "install training/requirements.txt in a dedicated environment before training"
        ) from exc
    if not torch.cuda.is_available():
        raise RuntimeError("QLoRA requires a CUDA-capable local training device")

    shard_paths = [Path(shard_manifest["directory"]) / shard["path"] for shard in shard_manifest.get("shards", [])]
    examples = load_training_examples(shard_paths)
    if not examples:
        raise ValueError("training manifest contains no replay or current records")
    set_seed(seed)
    quantization = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True,
    )
    tokenizer = AutoTokenizer.from_pretrained(model_id, use_fast=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    model = AutoModelForCausalLM.from_pretrained(
        model_id, quantization_config=quantization, device_map="auto"
    )
    model = prepare_model_for_kbit_training(model)
    model = get_peft_model(model, LoraConfig(
        r=16, lora_alpha=32, lora_dropout=0.05, bias="none",
        task_type="CAUSAL_LM", target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
    ))
    dataset = Dataset.from_list(examples).map(
        lambda batch: tokenizer(batch["text"], truncation=True, max_length=1024), batched=True
    )
    args = TrainingArguments(
        output_dir=str(output), per_device_train_batch_size=1,
        gradient_accumulation_steps=8, learning_rate=2e-4, num_train_epochs=1,
        logging_steps=10, save_strategy="steps", save_steps=100,
        save_total_limit=2, fp16=True, report_to="none",
    )
    trainer = Trainer(
        model=model, args=args, train_dataset=dataset,
        data_collator=DataCollatorForLanguageModeling(tokenizer, mlm=False),
    )
    result = trainer.train(resume_from_checkpoint=resume_from_checkpoint)
    trainer.save_model(str(output / "adapter"))
    tokenizer.save_pretrained(str(output / "adapter"))
    metadata.update({"torch": torch.__version__, "status": "trained", "metrics": result.metrics})
    (output / "training-metadata.json").write_text(json.dumps(metadata, indent=2, default=str), encoding="utf-8")
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description="Run benchmark-gated local QLoRA training")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--benchmark", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--resume")
    args = parser.parse_args()
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    print(json.dumps(train_qlora(args.model, manifest, args.benchmark, args.output, resume_from_checkpoint=args.resume), indent=2, default=str))


if __name__ == "__main__":
    main()
