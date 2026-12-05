import httpx

HTTP_TRANSIENT_RETRY_DELAY_SECONDS: float = 1.0
HTTP_RETRY_AFTER_MAXIMUM_SECONDS: int = 60
HTTP_TOO_MANY_REQUESTS_STATUS_CODE: int = 429
HTTP_TRANSIENT_GATEWAY_STATUS_CODES: frozenset[int] = frozenset({502, 503, 504})
HTTP_TRANSIENT_TRANSPORT_ERRORS: tuple[type[httpx.TransportError], ...] = (
    httpx.ReadTimeout,
    httpx.ConnectTimeout,
    httpx.ConnectError,
    httpx.RemoteProtocolError,
    httpx.ReadError,
)
