"""adv-llm — derlenmiş içeriği görev profiline göre güçlü modele tek sorguda analiz ettirir.

Sağlayıcı adaptör katmanını kendi taşır (Yol 2); Segmind Hermes provider'ı olarak tanıtılmaz.
"""

from __future__ import annotations


def register(ctx):
    """Plugin yüklendiğinde bir kez çağrılır. Tool kayıtları burada yapılır."""
    from . import clarify_middleware, schemas, tools
    from .core import config

    config.set_ctx(ctx)
    tools.set_state(ctx.state)
    clarify_middleware.settings()  # ayarları ilk okumada doğrula (bozuk tip → varsayılan)

    ctx.register_tool(
        name="consult", toolset="adv_llm", schema=schemas.CONSULT, handler=tools.consult
    )
    ctx.register_tool(
        name="refine", toolset="adv_llm", schema=schemas.REFINE, handler=tools.refine
    )
    ctx.register_middleware("tool_execution", clarify_middleware.tool_execution_middleware)
