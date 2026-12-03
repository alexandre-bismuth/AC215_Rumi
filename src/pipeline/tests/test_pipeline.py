import yaml

import pipeline


def compile_spec(tmp_path, **kwargs):
    hparams = {"epochs": 1, "lr": 2e-5, "batch_size": 32, "per_user": 0, "user_weight_power": 0.5}
    path = tmp_path / "pipeline.yaml"
    pipeline.compiler.Compiler().compile(
        pipeline.build("run1", hparams=hparams, **kwargs), str(path)
    )
    return yaml.safe_load(path.read_text())


def test_steps_and_paths(tmp_path):
    spec = compile_spec(tmp_path, snapshot="run1", prepare=True)
    tasks = spec["root"]["dag"]["tasks"]
    assert set(tasks) == {"prepare-data", "train", "evaluate", "register"}
    assert tasks["evaluate"]["dependentTasks"] == ["train"]
    assert tasks["register"]["dependentTasks"] == ["evaluate"]
    executors = spec["deploymentSpec"]["executors"]
    train = next(e["container"] for name, e in executors.items() if "train" in name)
    assert "gs://rumi-ac215-ml/training-data/run1/" in train["args"]
    assert "gs://rumi-ac215-ml/models/run1/" in train["args"]
    assert train["resources"]["accelerator"]["resourceCount"] == "1"
    # A failed train runs once more, resuming from its checkpoint (train.py).
    assert tasks["train"]["retryPolicy"]["maxRetryCount"] == 1
    prepare = next(e["container"] for name, e in executors.items() if "prepare" in name)
    assert prepare["resources"]["resourceMemoryLimit"] == "16G"
    evaluate = next(e["container"] for name, e in executors.items() if "evaluate" in name)
    assert evaluate["resources"]["accelerator"]["resourceCount"] == "1"
    # One image for both steps: train uses its entrypoint, evaluate runs evaluate.py.
    assert train["image"] == evaluate["image"] == pipeline.TRAIN_IMAGE
    assert "command" not in train
    assert evaluate["command"] == ["python", "evaluate.py"]


def test_no_gpu_runs_both_steps_on_cpu(tmp_path):
    spec = compile_spec(tmp_path, snapshot="run1", prepare=False, gpu=False)
    for executor in spec["deploymentSpec"]["executors"].values():
        assert "accelerator" not in executor["container"].get("resources", {})
    executors = spec["deploymentSpec"]["executors"]
    train = next(e["container"] for name, e in executors.items() if "train" in name)
    assert train["resources"]["resourceMemoryLimit"] == "32G"  # enough to fine-tune on CPU
    evaluate = next(e["container"] for name, e in executors.items() if "evaluate" in name)
    assert evaluate["resources"]["resourceMemoryLimit"] == "32G"


def test_existing_snapshot_skips_prepare(tmp_path):
    spec = compile_spec(tmp_path, snapshot="20261105-200", prepare=False)
    tasks = spec["root"]["dag"]["tasks"]
    assert "prepare-data" not in tasks
    assert "dependentTasks" not in tasks["train"]


def test_flex_start_waits_for_an_l4(tmp_path):
    spec = compile_spec(tmp_path, snapshot="run1", prepare=False, flex_start=True)
    assert set(spec["root"]["dag"]["tasks"]) == {"train", "evaluate", "register"}
    job = spec["components"]["comp-train"]["inputDefinitions"]["parameters"]
    assert job["strategy"]["defaultValue"] == "FLEX_START"
    assert job["service_account"]["defaultValue"] == pipeline.SERVICE_ACCOUNT
    pool = job["worker_pool_specs"]["defaultValue"][0]
    assert pool["machine_spec"]["accelerator_type"] == "NVIDIA_L4"
    assert "gs://rumi-ac215-ml/training-data/run1/" in pool["container_spec"]["args"]
    evaluate = spec["components"]["comp-evaluate"]["inputDefinitions"]["parameters"]
    assert evaluate["strategy"]["defaultValue"] == "FLEX_START"


def test_comparison_runs_skip_register_and_pass_the_weighting(tmp_path):
    spec = compile_spec(tmp_path, snapshot="run1", prepare=False, steps="no-register")
    assert set(spec["root"]["dag"]["tasks"]) == {"train", "evaluate"}
    executors = spec["deploymentSpec"]["executors"]
    args = next(e["container"] for name, e in executors.items() if "train" in name)["args"]
    assert args[args.index("--per-user") + 1] == "0"
    assert args[args.index("--user-weight-power") + 1] == "0.5"


def test_register_alone_for_a_chosen_run(tmp_path):
    spec = compile_spec(tmp_path, snapshot="run1", prepare=False, steps="register")
    assert set(spec["root"]["dag"]["tasks"]) == {"register"}


def test_images_of_one_run_replace_the_defaults(tmp_path):
    spec = compile_spec(
        tmp_path, snapshot="run1", prepare=True, train_image="t:abc", prepare_image="p:abc"
    )
    executors = spec["deploymentSpec"]["executors"]
    by_step = {s: next(e["container"] for n, e in executors.items() if s in n) for s in
               ("prepare", "train", "evaluate")}  # fmt: skip
    assert by_step["prepare"]["image"] == "p:abc"
    assert by_step["train"]["image"] == by_step["evaluate"]["image"] == "t:abc"
    assert by_step["evaluate"]["command"] == ["python", "evaluate.py"]


def test_main_passes_the_image_flags_to_the_compiled_pipeline(tmp_path, monkeypatch):
    # No --run: main only compiles pipeline.yaml. gcloud and git are replaced by a fake.
    def fake_run(cmd, **kwargs):
        out = "embed:serving" if cmd[0] == "gcloud" else "abc1234"
        return type("Done", (), {"stdout": out + "\n"})()

    monkeypatch.setattr(pipeline.subprocess, "run", fake_run)
    monkeypatch.chdir(tmp_path)
    argv = ["pipeline.py", "--snapshot", "20261106-200", "--train-image", "t:abc1234"]
    monkeypatch.setattr("sys.argv", argv)
    pipeline.main()
    spec = yaml.safe_load((tmp_path / "pipeline.yaml").read_text())
    images = {e["container"]["image"] for e in spec["deploymentSpec"]["executors"].values()
              if "container" in e and "image" in e["container"]}  # fmt: skip
    assert "t:abc1234" in images and pipeline.TRAIN_IMAGE not in images
