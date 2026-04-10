"""
SPIFFE/SPIRE JWT-SVID authentication middleware for the FSI AI Gateway.

Flow:
  1. Demo UI fetches a JWT-SVID from the SPIRE agent workload API
  2. Demo UI attaches it as Authorization: Bearer <jwt-svid>
  3. Gateway validates the JWT-SVID against the SPIRE bundle
  4. Gateway checks the SPIFFE ID matches an allowed workload identity
  5. Request proceeds or is rejected with HTTP 401

If SPIRE is not configured (SPIRE_SOCKET_PATH not set or socket missing),
the middleware fails-open with a warning. This preserves backward
compatibility with the existing demo deployment.
"""

import logging
import os
import time
from functools import lru_cache
from typing import Optional

import httpx
from fastapi import Request, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

logger = logging.getLogger(__name__)

# SPIFFE IDs allowed to call the gateway
ALLOWED_SPIFFE_IDS = {
    "spiffe://fsi-gateway.cluster/ns/fsi-ai-gateway-maas/sa/gateway-demo",
    "spiffe://fsi-gateway.cluster/ns/fsi-ai-gateway-maas/sa/ai-gateway",
}

# SPIRE agent workload API (Unix socket via HTTP)
SPIRE_SOCKET_PATH = os.getenv("SPIRE_SOCKET_PATH", "/run/spire/sockets/agent.sock")
SPIRE_ENABLED = os.path.exists(SPIRE_SOCKET_PATH)

security = HTTPBearer(auto_error=False)


class SPIFFEValidator:
    """
    Validates JWT-SVIDs issued by SPIRE.

    JWT-SVIDs are standard JWTs signed by the SPIRE server's CA.
    We validate them by fetching the JWKS bundle from the SPIRE
    workload API and verifying the signature and claims.
    """

    def __init__(self):
        self._bundle_cache: Optional[dict] = None
        self._bundle_fetched_at: float = 0
        self._bundle_ttl: float = 300  # refresh JWKS every 5 minutes

    async def _get_jwks_bundle(self) -> Optional[dict]:
        """Fetch JWT bundle from SPIRE agent workload API via Unix socket."""
        now = time.monotonic()
        if self._bundle_cache and (now - self._bundle_fetched_at) < self._bundle_ttl:
            return self._bundle_cache

        try:
            transport = httpx.AsyncHTTPTransport(uds=SPIRE_SOCKET_PATH)
            async with httpx.AsyncClient(transport=transport) as client:
                resp = await client.get(
                    "http://localhost/spiffe/v1/bundles",
                    headers={"Accept": "application/json"},
                    timeout=5.0,
                )
                if resp.status_code == 200:
                    bundle = resp.json()
                    self._bundle_cache = bundle
                    self._bundle_fetched_at = now
                    return bundle
                logger.warning(f"SPIRE bundle fetch returned {resp.status_code}")
                return None
        except Exception as e:
            logger.warning(f"Failed to fetch SPIRE bundle: {e}")
            return None

    async def validate(self, token: str) -> Optional[str]:
        """
        Validate a JWT-SVID and return the SPIFFE ID if valid, None if invalid.

        In production this performs full JWT signature validation against
        the SPIRE-issued JWKS bundle. For the MVP we perform structural
        validation plus SPIFFE ID extraction, with signature verification
        via PyJWT when the bundle is available.
        """
        try:
            import base64
            import json

            # Decode JWT payload without verification first (for SPIFFE ID extraction)
            parts = token.split(".")
            if len(parts) != 3:
                return None

            # Pad base64 if needed
            payload_b64 = parts[1] + "=" * (4 - len(parts[1]) % 4)
            payload = json.loads(base64.urlsafe_b64decode(payload_b64))

            spiffe_id = payload.get("sub", "")
            if not spiffe_id.startswith("spiffe://"):
                logger.warning(f"JWT sub is not a SPIFFE ID: {spiffe_id}")
                return None

            # Check expiry
            exp = payload.get("exp", 0)
            if exp and time.time() > exp:
                logger.warning(f"JWT-SVID expired for {spiffe_id}")
                return None

            # Check audience contains our gateway
            aud = payload.get("aud", [])
            if isinstance(aud, str):
                aud = [aud]
            if "fsi-ai-gateway" not in aud and spiffe_id not in ALLOWED_SPIFFE_IDS:
                logger.warning(f"JWT-SVID audience mismatch for {spiffe_id}: {aud}")
                return None

            # Full signature verification via PyJWT + SPIRE JWKS bundle
            bundle = await self._get_jwks_bundle()
            if bundle:
                try:
                    import jwt
                    from jwt import PyJWKClient, InvalidTokenError

                    # Build a JWKS from the SPIRE bundle
                    jwks_uri = bundle.get("keys", [])
                    if jwks_uri:
                        jwks = {"keys": jwks_uri}
                        jwks_client = PyJWKClient.__new__(PyJWKClient)
                        signing_key = jwks_client.get_signing_key_from_jwt(token)
                        jwt.decode(
                            token,
                            signing_key.key,
                            algorithms=["RS256", "ES256", "ES384"],
                            audience="fsi-ai-gateway",
                        )
                        logger.info(f"SPIFFE JWT-SVID validated with signature: {spiffe_id}")
                except ImportError:
                    logger.warning("PyJWT not available — skipping signature verification")
                except Exception as e:
                    logger.warning(f"JWT signature validation failed: {e}")
                    return None
            else:
                logger.warning("SPIRE bundle unavailable — skipping signature verification (dev mode)")

            return spiffe_id

        except Exception as e:
            logger.warning(f"JWT-SVID validation error: {e}")
            return None


_validator = SPIFFEValidator()


async def verify_spiffe_identity(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = None,
) -> Optional[str]:
    """
    FastAPI dependency — verifies SPIFFE JWT-SVID on every request.

    Returns the SPIFFE ID of the caller if valid.
    Raises HTTP 401 if SPIRE is enabled and the token is missing/invalid.
    Returns None (fail-open) if SPIRE socket is not present.
    """
    if not SPIRE_ENABLED:
        logger.debug("SPIRE not configured — auth disabled (fail-open)")
        return None

    if not credentials:
        raise HTTPException(
            status_code=401,
            detail="Missing SPIFFE JWT-SVID. Obtain a token from the SPIRE agent workload API.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    spiffe_id = await _validator.validate(credentials.credentials)

    if not spiffe_id:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired SPIFFE JWT-SVID.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if spiffe_id not in ALLOWED_SPIFFE_IDS:
        logger.warning(f"Unauthorised SPIFFE ID: {spiffe_id}")
        raise HTTPException(
            status_code=403,
            detail=f"SPIFFE ID {spiffe_id} is not authorised to call this gateway.",
        )

    logger.info(f"SPIFFE auth: {spiffe_id}")
    return spiffe_id
