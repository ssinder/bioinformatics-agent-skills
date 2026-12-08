"""bioagent_core - 共享工具层

为所有生物信息学技能提供统一的路径配置、日志、HTTP 重试与命令行入口。
所有技能脚本都应通过本模块获取路径与日志，禁止在脚本内硬编码绝对路径。

Usage:
    from bioagent_core import get_logger, resolve_path, http_session, cli_parser, bootstrap_cli
"""

from .cli import SkillError, bootstrap_cli, cli_parser, run_cli
from .config import (
    ProjectConfig,
    ensure_dir,
    get_config,
    get_project_root,
    resolve_path,
)
from .http import HttpError, get_json, http_session, post_json
from .io_utils import (
    ensure_unicode_csv,
    read_csv_safe,
    read_fasta,
    write_csv,
    write_fasta,
)
from .logging_utils import get_logger, setup_logging
from .optional_deps import (
    MissingDependencyError,
    is_available,
    optional_import,
    require,
)

__version__ = "1.0.0"

__all__ = [
    "ProjectConfig",
    "get_config",
    "resolve_path",
    "ensure_dir",
    "get_project_root",
    "get_logger",
    "setup_logging",
    "http_session",
    "HttpError",
    "get_json",
    "post_json",
    "cli_parser",
    "run_cli",
    "bootstrap_cli",
    "SkillError",
    "read_fasta",
    "write_fasta",
    "read_csv_safe",
    "write_csv",
    "ensure_unicode_csv",
    "MissingDependencyError",
    "optional_import",
    "require",
    "is_available",
    "__version__",
]
