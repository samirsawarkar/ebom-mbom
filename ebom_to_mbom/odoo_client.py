"""
ebom_to_mbom/odoo_client.py
Odoo external API: XML-RPC by default; Odoo 19+ JSON-2 when ODOO_API_KEY is set (bearer token).
"""
import logging
import xmlrpc.client
from typing import Any, Optional

import requests

from .config import ODOO_API_KEY, ODOO_DB, ODOO_PASSWORD, ODOO_URL, ODOO_USER

logger = logging.getLogger(__name__)


class OdooError(Exception):
    """Raised when an Odoo API call fails."""


def _fault(exc: xmlrpc.client.Fault) -> OdooError:
    return OdooError(getattr(exc, "faultString", str(exc)) or str(exc))


class OdooClient:
    """
    Odoo client: XML-RPC (default) or JSON-2 (Odoo 19+) when ``api_key`` / ``ODOO_API_KEY`` is set.

    XML-RPC: {ODOO_URL}/xmlrpc/2/common + /object
    JSON-2: POST {ODOO_URL}/json/2/<model>/<method> with ``Authorization: bearer <key>``
    """

    def __init__(
        self,
        url: str = ODOO_URL,
        db: str = ODOO_DB,
        user: str = ODOO_USER,
        password: str = ODOO_PASSWORD,
        api_key: Optional[str] = None,
    ):
        self.base_url = url.rstrip("/")
        self.db = db
        self.user = user
        self.password = password
        raw_key = ODOO_API_KEY if api_key is None else api_key
        self._api_key: Optional[str] = str(raw_key).strip() or None
        self._uid: Optional[int] = None
        self._common: Optional[xmlrpc.client.ServerProxy] = None
        self._object: Optional[xmlrpc.client.ServerProxy] = None

    # ── Auth ────────────────────────────────────────────────────────────────────

    def authenticate(self) -> bool:
        if not (self.db and self.user and self.password):
            raise OdooError(
                "Missing Odoo credentials: set ODOO_DB, ODOO_USER, and ODOO_PASSWORD in .env"
            )
        common_url = f"{self.base_url}/xmlrpc/2/common"
        object_url = f"{self.base_url}/xmlrpc/2/object"
        try:
            self._common = xmlrpc.client.ServerProxy(common_url, allow_none=True)
            uid = self._common.authenticate(self.db, self.user, self.password, {})
        except OSError as exc:
            raise OdooError(f"Cannot reach Odoo at {self.base_url}: {exc}") from exc
        except xmlrpc.client.Fault as exc:
            raise _fault(exc) from exc

        if not uid:
            ver_info: Any = None
            reach = ""
            try:
                ver_info = self._common.version()  # type: ignore[union-attr]
                reach = f" Server responded to RPC (version={ver_info!r})."
            except Exception:
                reach = " Could not read server version via XML-RPC; verify ODOO_URL (scheme, host, no trailing path)."

            serie = ""
            if isinstance(ver_info, dict):
                serie = str(ver_info.get("server_serie") or ver_info.get("server_version") or "")
            looks_saas = "saas" in serie.lower() or ".odoo.com" in self.base_url.lower()

            saas_hint = ""
            if looks_saas:
                saas_hint = (
                    " This host looks like Odoo Online: external XML-RPC may be unavailable on One App Free / Standard "
                    "(Custom+ typically required — see Odoo pricing). "
                    "If your plan allows API access: set a database password on the user you use for RPC "
                    "(Settings → Users & Companies → Users → your user → Action → Change Password); "
                    "Odoo Online logins often have no local password until then. "
                    "Use that password or an API key as ODOO_PASSWORD (2FA → Preferences → Account Security → New API Key). "
                    "ODOO_USER must match the user's Login on that user form (often your email). "
                    "On Odoo 19+ you can instead set ODOO_API_KEY to that API key: this app will use JSON-2 (/json/2) "
                    "and skip XML-RPC login (often works when authenticate returns no uid). "
                )

            raise OdooError(
                "Odoo XML-RPC authentication failed (no user id returned)."
                + reach
                + saas_hint
                + "Also verify ODOO_DB is exact (login URL ?db=…); wrong db name returns no uid."
            )
        self._uid = int(uid)
        self._object = xmlrpc.client.ServerProxy(object_url, allow_none=True)
        logger.info("Odoo XML-RPC auth OK (uid=%s)", self._uid)
        return True

    def _require_auth(self) -> None:
        if self._api_key:
            if not self.db:
                raise OdooError(
                    "Odoo JSON-2 mode requires ODOO_DB and ODOO_API_KEY in .env "
                    "(X-Odoo-Database + bearer token)."
                )
            return
        if self._uid is None:
            self.authenticate()

    def _json2_post(self, model: str, method: str, body: dict) -> Any:
        assert self._api_key is not None
        # Path matches Odoo docs, e.g. /json/2/product.product/search_read
        url = f"{self.base_url}/json/2/{model}/{method}"
        headers = {
            "Authorization": f"bearer {self._api_key}",
            "Content-Type": "application/json; charset=utf-8",
            "User-Agent": "ebom-to-mbom/1",
        }
        if self.db:
            headers["X-Odoo-Database"] = self.db
        try:
            r = requests.post(url, headers=headers, json=body, timeout=120)
        except OSError as exc:
            raise OdooError(f"Cannot reach Odoo JSON-2 at {self.base_url}: {exc}") from exc
        if r.status_code >= 400:
            try:
                err = r.json()
                msg = err.get("message") or err.get("name") or r.text[:800]
            except Exception:
                msg = r.text[:800] if r.text else f"HTTP {r.status_code}"
            raise OdooError(f"Odoo JSON-2 error ({r.status_code}): {msg}")
        if not r.content.strip():
            return None
        return r.json()

    def _execute_kw_json2(self, model: str, method: str, args: list, kwargs: dict) -> Any:
        if method == "search_read":
            domain = args[0] if args else []
            body = {"domain": domain, **kwargs}
            return self._json2_post(model, method, body)
        if method == "create":
            if len(args) != 1:
                raise OdooError(f"JSON-2 create expects one vals dict in args, got {args!r}")
            return self._json2_post(model, method, {"vals": args[0]})
        raise OdooError(f"Odoo JSON-2 transport does not implement execute_kw for {model}.{method}")

    def execute_kw(
        self,
        model: str,
        method: str,
        args: list,
        kwargs: Optional[dict] = None,
    ) -> Any:
        """Call models.execute_kw (XML-RPC) or the JSON-2 equivalent when ODOO_API_KEY is set."""
        kw = kwargs or {}
        self._require_auth()
        if self._api_key:
            return self._execute_kw_json2(model, method, args, kw)
        assert self._object is not None
        try:
            return self._object.execute_kw(
                self.db,
                self._uid,
                self.password,
                model,
                method,
                args,
                kw,
            )
        except xmlrpc.client.Fault as exc:
            raise _fault(exc) from exc

    # ── Products & BOM ──────────────────────────────────────────────────────────

    def find_product(self, name: str) -> Optional[int]:
        rows = self.execute_kw(
            "product.product",
            "search_read",
            [[["name", "=", name]]],
            {"fields": ["id", "name"], "limit": 1},
        )
        if not rows:
            return None
        return int(rows[0]["id"])

    def get_product_tmpl_id(self, product_id: int) -> int:
        rows = self.execute_kw(
            "product.product",
            "search_read",
            [[["id", "=", product_id]]],
            {"fields": ["id", "product_tmpl_id"], "limit": 1},
        )
        if not rows:
            raise OdooError(f"product.product id={product_id} not found")
        tmpl = rows[0].get("product_tmpl_id")
        if isinstance(tmpl, (list, tuple)):
            return int(tmpl[0])
        if isinstance(tmpl, int):
            return tmpl
        raise OdooError(f"Could not read product_tmpl_id for product {product_id}: {rows[0]!r}")

    def create_product(self, name: str, product_type: str = "consu") -> int:
        """
        Create a stockable good (BOM-compatible). Odoo 17+ uses type 'consu' for Goods
        plus is_storable; legacy 'product' was removed (Odoo 19 raises ValueError on it).
        """
        existing = self.find_product(name)
        if existing:
            logger.info("Product '%s' already exists (id=%d)", name, existing)
            return existing
        if product_type == "product":
            product_type = "consu"  # Odoo 17+ renamed storable goods
        # Goods: consu + track inventory (replaces old storable type 'product')
        vals: dict = {"name": name, "type": product_type, "is_storable": True}
        if product_type == "service":
            vals = {"name": name, "type": "service"}
        pid = self.execute_kw(
            "product.product",
            "create",
            [vals],
        )
        logger.info("Created product '%s' → id=%s", name, pid)
        return int(pid)

    def create_bom(self, product_id: int, product_name: str, bom_type: str = "normal") -> int:
        tmpl_id = self.get_product_tmpl_id(product_id)
        bom_id = self.execute_kw(
            "mrp.bom",
            "create",
            [
                {
                    "product_id": product_id,
                    "product_tmpl_id": tmpl_id,
                    "product_qty": 1.0,
                    "type": bom_type,
                    "code": product_name,
                }
            ],
        )
        logger.info("Created BOM for product id=%d → bom_id=%s", product_id, bom_id)
        return int(bom_id)

    def create_bom_line(
        self,
        bom_id: int,
        component_product_id: int,
        qty: float,
        uom_name: str = "Units",
    ) -> int:
        line_id = self.execute_kw(
            "mrp.bom.line",
            "create",
            [
                {
                    "bom_id": bom_id,
                    "product_id": component_product_id,
                    "product_qty": qty,
                }
            ],
        )
        return int(line_id)

    # ── High-level MBOM push ────────────────────────────────────────────────────

    def push_mbom(self, mbom_tree) -> dict:
        """
        Push a complete MBOMTree into Odoo.
        Requires the Manufacturing (mrp) app installed on the database.
        """
        self._require_auth()
        if self._api_key:
            logger.info("Odoo push using JSON-2 API (bearer ODOO_API_KEY)")
        summary: dict = {"product": {}, "assemblies": []}

        fp_id = self.create_product(mbom_tree.product_name)
        fp_bom_id = self.create_bom(fp_id, mbom_tree.product_code)
        summary["product"] = {"id": fp_id, "bom_id": fp_bom_id, "name": mbom_tree.product_name}

        for assembly in mbom_tree.assemblies:
            asm_id = self.create_product(assembly.name)
            asm_bom_id = self.create_bom(asm_id, assembly.code)
            self.create_bom_line(fp_bom_id, asm_id, 1.0)

            lines = []
            for comp in assembly.components:
                comp_id = self.create_product(comp.description)
                line_id = self.create_bom_line(asm_bom_id, comp_id, comp.qty)
                lines.append(
                    {"component": comp.item_code, "product_id": comp_id, "line_id": line_id}
                )

            summary["assemblies"].append(
                {
                    "code": assembly.code,
                    "name": assembly.name,
                    "product_id": asm_id,
                    "bom_id": asm_bom_id,
                    "lines": lines,
                }
            )

        logger.info("MBOM push complete. %d assemblies created.", len(summary["assemblies"]))
        return summary
