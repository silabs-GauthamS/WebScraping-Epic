import time
import requests


class JiraClient:
    def __init__(self, base_url: str, token: str, timeout_seconds=90, retry_count=2):
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.retry_count = retry_count
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        })

    def _request(self, method: str, path: str, **kwargs):
        url = path if path.startswith("http") else f"{self.base_url}{path}"
        kwargs.setdefault("timeout", self.timeout_seconds)
        last_error = None
        retryable = {429, 502, 503, 504}
        for attempt in range(self.retry_count + 1):
            try:
                response = self.session.request(method, url, **kwargs)
                if response.status_code in retryable and attempt < self.retry_count:
                    time.sleep(2 ** attempt)
                    continue
                if not response.ok:
                    detail = (response.text or "").strip()
                    raise requests.HTTPError(
                        f"{response.status_code} Client Error: {detail} for url: {response.url}"
                        if response.status_code < 500
                        else f"{response.status_code} Server Error: {detail} for url: {response.url}",
                        response=response,
                    )
                return response
            except requests.RequestException as exc:
                last_error = exc
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if attempt < self.retry_count and (status is None or status in retryable):
                    time.sleep(2 ** attempt)
                    continue
                raise
        if last_error is not None:
            raise last_error
        raise RuntimeError("Jira request failed after retries")

    def search(self, jql: str, fields=None, start_at=0, max_results=100, expand=None):
        payload = {
            "jql": jql,
            "startAt": start_at,
            "maxResults": max_results,
        }
        if fields is not None:
            payload["fields"] = [fields] if isinstance(fields, str) else list(fields)
        if expand:
            payload["expand"] = [expand] if isinstance(expand, str) else list(expand)
        response = self._request("POST", "/rest/api/2/search", json=payload)
        return response.json()

    def search_all(self, jql: str, fields=None, page_size=100, expand=None):
        issues = []
        start_at = 0
        names = {}
        total = None
        while True:
            page = self.search(
                jql,
                fields=fields,
                start_at=start_at,
                max_results=page_size,
                expand=expand,
            )
            if total is None:
                total = page.get("total", 0)
                names = page.get("names") or names
            batch = page.get("issues") or []
            issues.extend(batch)
            start_at += len(batch)
            if not batch or start_at >= total:
                break
        return {"total": total, "issues": issues, "names": names}
