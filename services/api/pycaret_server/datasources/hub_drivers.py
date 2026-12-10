"""Token-only connections: Hugging Face Hub, Weights & Biases, Comet.

They are not table sources. A connection of these kinds holds an API token (a linked secret) so the
import / export tools can use it, and gives the web app a **Test** button with the same coded
failures as every other connector. ``list_tables`` is empty; ``introspect`` / ``read_full`` refuse.
"""

from __future__ import annotations

from typing import Any

from pycaret_server.datasources import connect_errors as ce
from pycaret_server.datasources.base import (
    DatasourceDriver,
    DatasourceDriverError,
    ProbedConnection,
    SchemaDescription,
)
from pycaret_server.datasources.object_errors import IntegrationError


class _TokenDriver(ProbedConnection, DatasourceDriver):
    kind = "huggingface"

    def _check(self, config: dict[str, Any], secret: str) -> None:
        raise NotImplementedError

    def check_connection(self, *, config: dict[str, Any], secret_value: str | None) -> None:
        token = (secret_value or "").strip()
        if not token:
            raise IntegrationError(ce.CREDENTIALS_MISSING)
        try:
            self._check(config, token)
        except IntegrationError:
            raise
        except Exception as exc:  # noqa: BLE001
            from pycaret_server.interop.errors import InteropError

            if isinstance(exc, InteropError):
                if exc.code == "hf_token_invalid":
                    raise IntegrationError(ce.AUTH_FAILED) from exc
                raise IntegrationError(ce.INVALID_CONFIG, str(exc), detail=True) from exc
            raise

    def list_tables(self, *, config: dict[str, Any], secret_value: str | None) -> list[str]:  # noqa: ARG002
        return []

    def introspect(
        self, *, config: dict[str, Any], secret_value: str | None, sample_rows: int = 20  # noqa: ARG002
    ) -> SchemaDescription:
        raise DatasourceDriverError("This connection holds a token; it is not a table to read.")

    def read_full(self, *, config: dict[str, Any], secret_value: str | None) -> Any:  # noqa: ARG002
        raise DatasourceDriverError("This connection holds a token; it is not a table to read.")


class HuggingFaceDriver(_TokenDriver):
    kind = "huggingface"

    def _check(self, config: dict[str, Any], secret: str) -> None:  # noqa: ARG002
        from pycaret_server.interop import huggingface

        huggingface.whoami(secret)


class WandbDriver(_TokenDriver):
    kind = "wandb"

    def _check(self, config: dict[str, Any], secret: str) -> None:
        from pycaret_server.interop import wandb_source

        wandb_source.check_token(config, secret)


class CometDriver(_TokenDriver):
    kind = "comet"

    def _check(self, config: dict[str, Any], secret: str) -> None:
        from pycaret_server.interop import run_export

        run_export.check_comet(config, secret)
