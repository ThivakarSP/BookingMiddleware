import yaml
from pathlib import Path
from src.engine.domain_adapter import DomainConfig

_ALLOWED_CONFIG_DIR = Path("config/domains").resolve()

def load_domain_config(filepath: str | Path) -> DomainConfig:
    resolved = Path(filepath).resolve()
    if not str(resolved).startswith(str(_ALLOWED_CONFIG_DIR)):
        raise ValueError(f"Config path outside allowed directory: {filepath}")
    with open(resolved, 'r') as f:
        data = yaml.safe_load(f)
    return DomainConfig(**data)
