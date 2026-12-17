"""Shared rendering primitives that know nothing about any resource payload.

Resource-specific renderers belong to their module: Bug export documents live
in ``zentao_cli.modules.bugs.documents`` and the terminal views in
``zentao_cli.modules.<resource>.rendering``. Only payload-agnostic helpers stay
here, which is why this package must not import ``zentao_cli.modules.*``.
"""
