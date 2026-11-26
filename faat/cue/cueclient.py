import asyncio
import base64
import json
import logging
import time

import httpx2
from httpx2.websockets import HTTPXWSException

log = logging.getLogger(__name__)


class CueClient:
    def __init__(self, url, key):
        self.url = url
        self.key = key
        self._session = httpx2.Client(base_url=url, headers={"AUTHORIZATION": f"Bearer {key}"})

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def close(self):
        self._session.close()

    def listen(self, cue_names):
        while True:
            log.debug("Connecting")
            try:
                with self._session.websocket("api/listen", params={"name": cue_names}) as ws:
                    log.debug("Waiting for cue")
                    while True:
                        value = json.loads(ws.receive_text())
                        if value["content"]:
                            value["content"] = base64.b64decode(value["content"])
                        yield value
            except httpx2.TransportError, HTTPXWSException:
                log.info("Connection error. Waiting to reconnect.")
                time.sleep(3)

    def post(self, cue_names, content=None):
        if isinstance(content, str):
            content = content.encode("utf-8")
        r = self._session.post("api/cues", params={"name": cue_names}, content=content)
        r.raise_for_status()


class AsyncCueClient:
    def __init__(self, url, key):
        self.url = url
        self.key = key
        self._session = httpx2.AsyncClient(base_url=url, headers={"AUTHORIZATION": f"Bearer {key}"})

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.close()

    async def close(self):
        await self._session.aclose()

    async def listen(self, cue_names):
        # The websocket session holds an anyio task group, which must be exited in the task
        # that entered it. An async generator abandoned with `break` is closed later from a
        # different task, so the connection lives in its own task and feeds this one cues.
        cues = asyncio.Queue()
        receiver = asyncio.create_task(self._receive_cues(cue_names, cues))
        receiver.add_done_callback(lambda _: cues.shutdown())
        try:
            while True:
                try:
                    message = await cues.get()
                except asyncio.QueueShutDown:
                    receiver.result()  # re-raise whatever stopped the receiver
                    return
                value = json.loads(message)
                if value["content"]:
                    value["content"] = base64.b64decode(value["content"])
                yield value
        finally:
            receiver.cancel()
            await asyncio.wait((receiver,))  # let it close the websocket cleanly

    async def _receive_cues(self, cue_names, cues):
        while True:
            log.debug("Connecting")
            try:
                async with self._session.websocket("api/listen", params={"name": cue_names}) as ws:
                    log.debug("Waiting for cue")
                    while True:
                        cues.put_nowait(await ws.receive_text())
            # except* because the session's task group wraps disconnects in an ExceptionGroup
            except* httpx2.TransportError, HTTPXWSException:
                log.info("Connection error. Waiting to reconnect.")
                await asyncio.sleep(3)

    async def post(self, cue_names, content=None):
        if isinstance(content, str):
            content = content.encode("utf-8")
        r = await self._session.post("api/cues", params={"name": cue_names}, content=content)
        r.raise_for_status()
