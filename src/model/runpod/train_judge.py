import os
from pathlib import Path

import torch
from datasets import load_dataset
from peft import LoraConfig
from transformers import AutoTokenizer
from trl import SFTConfig, SFTTrainer

base_path = os.environ["ADGUARD_BASE_DIR"]
max_length = 4096
smoke_steps = int(os.environ.get("ADGUARD_SMOKE_STEPS", "-1"))
run_name = os.environ.get("ADGUARD_RUN_NAME", "adguard-judge-v1")
if smoke_steps > 0:
    run_name += "-smoke"
checkpoint_dir = Path("checkpoints") / run_name
artifact_dir = Path("artifacts") / run_name
resume_value = os.environ.get("ADGUARD_RESUME_CHECKPOINT")
resume = Path(resume_value).resolve() if resume_value else None
if artifact_dir.exists() or (checkpoint_dir.exists() and resume is None):
    raise FileExistsError(f"Use a new run name or resume from {checkpoint_dir}")
if resume and (resume.parent != checkpoint_dir.resolve() or not resume.is_dir()):
    raise ValueError(f"Resume from a checkpoint under {checkpoint_dir}")
tokenizer = AutoTokenizer.from_pretrained(base_path, local_files_only=True)
dataset = load_dataset(
    "json",
    data_files={"train": "train.jsonl", "validation": "validation.jsonl"},
)

for split in ("train", "validation"):
    for line_no, row in enumerate(dataset[split], start=1):
        token_ids = tokenizer.apply_chat_template(
            row["prompt"] + row["completion"],
            tokenize=True,
            return_dict=True,
            truncation=False,
        )["input_ids"]
        if len(token_ids) > max_length:
            raise ValueError(f"{split}:{line_no} has {len(token_ids)} tokens")

trainer = SFTTrainer(
    model=base_path,
    processing_class=tokenizer,
    train_dataset=dataset["train"],
    eval_dataset=dataset["validation"],
    args=SFTConfig(
        output_dir=str(checkpoint_dir),
        model_init_kwargs={"dtype": torch.bfloat16, "local_files_only": True},
        bf16=True,
        gradient_checkpointing=True,
        max_length=max_length,
        eos_token="<|im_end|>",
        completion_only_loss=True,
        per_device_train_batch_size=1,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=8,
        learning_rate=1e-4,
        num_train_epochs=2,
        max_steps=smoke_steps,
        eval_strategy="epoch",
        save_strategy="epoch",
        prediction_loss_only=True,
        logging_steps=1,
        seed=42,
        report_to="none",
    ),
    peft_config=LoraConfig(
        task_type="CAUSAL_LM",
        r=16,
        lora_alpha=32,
        lora_dropout=0.05,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj"],
    ),
)

trainer.train(resume_from_checkpoint=str(resume) if resume else None)
trainer.save_model(str(artifact_dir))
