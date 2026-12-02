// Error bodies from the API are JSON `{detail}`; fall back when they are not.
export async function errorDetail(res, fallback) {
  try {
    const body = await res.json();
    if (typeof body?.detail === 'string' && body.detail) return body.detail;
  } catch {
    // body was not JSON
  }
  return fallback;
}
