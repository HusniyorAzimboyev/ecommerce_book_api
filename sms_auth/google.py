"""Check a Google Identity Services ID token (the "credential" the Google button returns)."""
import jwt
from django.conf import settings

_jwks = jwt.PyJWKClient("https://www.googleapis.com/oauth2/v3/certs", cache_keys=True, lifespan=3600)
ISSUERS = ("accounts.google.com", "https://accounts.google.com")


class GoogleTokenError(Exception):
    pass


def verify_id_token(credential):
    """Return the token's claims if Google signed it for our client; raise GoogleTokenError otherwise."""
    if not settings.GOOGLE_CLIENT_ID:
        raise GoogleTokenError("Google sign-in is not configured")
    try:
        key = _jwks.get_signing_key_from_jwt(credential)
        claims = jwt.decode(
            credential,
            key.key,
            algorithms=["RS256"],
            audience=settings.GOOGLE_CLIENT_ID,
            options={"require": ["exp", "iss", "sub", "aud"]},
        )
    except (jwt.PyJWTError, jwt.PyJWKClientError) as exc:
        raise GoogleTokenError(str(exc)) from exc
    if claims.get("iss") not in ISSUERS:
        raise GoogleTokenError("Wrong issuer")
    if not claims.get("email") or not claims.get("email_verified"):
        raise GoogleTokenError("Google account has no verified email")
    return claims
