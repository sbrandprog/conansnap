class ConansnapError(Exception):
    exit_code = 1


class ConfigError(ConansnapError):
    exit_code = 2


class PreflightError(ConansnapError):
    exit_code = 2


class ExportError(ConansnapError):
    exit_code = 1
