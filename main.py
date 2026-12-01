from pathlib import Path
import yaml
from engine.orchestrator import run_pipeline


def main() -> None:
    active_cfg = yaml.safe_load(Path("config/active_theme.yaml").read_text(encoding="utf-8"))
    theme_name = active_cfg["active_theme"]
    theme_cfg = yaml.safe_load(
        Path(f"config/themes/{theme_name}/theme.yaml").read_text(encoding="utf-8")
    )
    models_cfg = yaml.safe_load(Path("config/models.yaml").read_text(encoding="utf-8"))
    run_pipeline(theme_cfg=theme_cfg, models_cfg=models_cfg)


if __name__ == "__main__":
    main()
