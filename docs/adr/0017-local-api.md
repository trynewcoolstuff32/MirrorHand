# 17. Local API

Status: accepted, 2026-12-22. Tested with an invented iPhone, not on a device.

## Context

The Windows app, the VS Code extension and people's own scripts need the state, the picture and the control of the iPhone at the same time. The Bluetooth part has a port of its own, but it knows nothing about pictures, skills or reports.

Every web page can send requests to 127.0.0.1, and other programs run under the same account. An open door to the iPhone would be worse than none.

## Decision

- **HTTP on 127.0.0.1** with JSON, Server-Sent Events for changes and a stream of JPEG files for the live picture. Every language has a client for that. A named pipe would be out of reach for web pages, but also for curl.
- **A small server of our own** on plain sockets, in `mirrorhand/api.py`. The one in Python's library waits as long as a client sends a byte now and then, accepts headers that can be understood in two ways, and starts any number of threads.
- **One connection, one request.** A second request hidden behind the first is never read, and no idle connection holds a thread. A new connection costs 1 ms.
- **Web pages stay out four times:** no page knows the token, `Host` must be 127.0.0.1 or localhost, a request with `Origin` or `Sec-Fetch-Site` is refused, and a body must be marked as JSON.
- **Places for strangers are limited.** Of the connections that have not shown the token, 64 may be open. One more pushes out the oldest. With the token there are 64 other places, and nobody is pushed out.
- **The functions are the documentation.** Path, fields, types and defaults come from the signatures in `Services`. The tests compare them with [docs/API.md](../API.md). A part that is missing answers with status 501, so the app can be built before all parts exist.
- **Of the states, only the newest counts.** A client that was slow or away is up to date after one event. Each picture is fetched once and encoded once per size and format.
- **To cancel long work, hang up.** That needs no second request and no list of running work, and it also works when the client crashes.
- **The extension has no packages and no build step.** The token stays in the extension. The page with the picture gets only pictures and texts, and may load nothing else.

## Consequences

- A new request is one function in `Services` and one row in docs/API.md.
- Websites cannot use the API, even if their owner wants it. A local web tool needs a small server that passes the requests on.
- The port can differ from 8766, and the token changes with every start. Clients read `api.json` again when a connection fails.

## Limits

- The token opens everything. A program or an AI agent that can read the user folder could also answer the questions meant for the human. Windows does not separate programs of the same account.
- The API cannot know whether a human or an AI reads an answer. It hides from `GET /v1/look` what an AI should not see, but the pictures show everything.
- From WSL and from containers, 127.0.0.1 is usually another computer.
- The extension was tested with a stand-in for VS Code, and its page in Microsoft Edge. Nobody has used it in VS Code yet.
