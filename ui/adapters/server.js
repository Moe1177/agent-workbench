if (/^#[\w-]{43}$/.test(location.hash)) {
  sessionStorage.setItem("token", location.hash.slice(1));
  history.replaceState(null, "", "#now");
}
const token = sessionStorage.getItem("token");

const call = (path, body) =>
  fetch(`/api/${path}`, {
    method: body ? "POST" : "GET",
    headers: {
      "X-Workbench-Token": token,
      ...(body && { "Content-Type": "application/json" }),
    },
    body: body && JSON.stringify(body),
  });

async function api(path, body) {
  const response = await call(path, body);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

async function* beats() {
  const response = await call("alive");
  if (!response.ok) return;
  const reader = response.body.getReader();
  for (let beat = 0; ; ) {
    const { done, value } = await reader.read();
    if (done) return;
    if (value.includes(10)) yield beat++;
  }
}
