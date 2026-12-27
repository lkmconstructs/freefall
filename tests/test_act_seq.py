"""freefall_act with the `seq` of the picture the caller chose its points on.

Without it a pixel line is mapped on the newest frame, so a click chosen on an
older picture is never found stale: the frame is compared with itself.
"""

import asyncio
from io import BytesIO

import pytest
from PIL import Image

from freefall.server.session import HEADER

from test_elements import FIELD, SEARCH, client, payload
from test_server import send, until


def picture(seq, color):
    out = BytesIO()
    Image.new("RGB", (128, 96), color).save(out, "JPEG")
    return HEADER.pack(1, float(seq), seq) + out.getvalue()


async def show(ws, s, seq, color):
    await ws.send(picture(seq, color))
    await send(ws, "media.frame.meta", seq=seq, display=7)
    assert await s.ring.wait_for(lambda f: f.seq == seq and f.meta.get("meta_received"), 2)
    # A named, harmless button under the point: the gate has nothing to ask.
    await send(ws, "ax.elements", **payload(FIELD, SEARCH, table=f"t{seq}", seq=seq))


async def answer(ws, work):
    """The act's results; a line that reaches the client is acknowledged."""
    reached = asyncio.create_task(until(ws, "computer.commands"))
    await asyncio.wait({reached, work}, return_when=asyncio.FIRST_COMPLETED, timeout=5)
    sent = reached.done()
    if sent:
        c = reached.result()["cmds"][0]
        await send(ws, "computer.command.results", results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)])
    else:
        reached.cancel()
    return sent, await work


async def observed_then_changed(ws, s, frames=1):
    """Observe a white screen; it is black by the time the caller acts."""
    await show(ws, s, 18, "white")
    seen = (await s.call("observe"))["seq"]
    assert seen == 18
    s.ring.newest().t -= 5  # the caller thought for five seconds
    for i in range(frames):
        await show(ws, s, 19 + i, "black")
    return seen


@pytest.mark.parametrize("frames", [1, 12])  # 12: more than the ring keeps
def test_a_click_chosen_on_an_older_picture_is_stale(frames):
    async def run():
        async with client() as (ws, s):
            seen = await observed_then_changed(ws, s, frames)
            sent, out = await answer(ws, asyncio.create_task(s.call("act", lines=["click 105 18"], seq=seen)))
            assert not sent
            assert "stale_target" in out[-1]

    asyncio.run(run())


def test_a_click_on_an_unchanged_screen_still_runs():
    async def run():
        async with client() as (ws, s):
            await show(ws, s, 18, "white")
            seen = (await s.call("observe"))["seq"]
            s.ring.newest().t -= 5
            await show(ws, s, 19, "white")
            sent, out = await answer(ws, asyncio.create_task(s.call("act", lines=["click 105 18"], seq=seen)))
            assert sent and "ok" in out[-1]

    asyncio.run(run())


def test_a_click_long_after_observe_goes_out_on_a_frame_the_client_still_maps():
    async def run():
        async with client() as (ws, s):
            await show(ws, s, 18, "white")
            seen = (await s.call("observe"))["seq"]
            s.ring.newest().t -= 10
            for seq in range(19, 60):  # clients keep the mapping of their last 16 frames
                await show(ws, s, seq, "white")
            work = asyncio.create_task(s.call("act", lines=["click 105 18"], seq=seen))
            c = (await until(ws, "computer.commands"))["cmds"][0]
            await send(ws, "computer.command.results", results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)])
            assert c["frame_seq"] == 59
            assert "ok" in (await work)[-1]

    asyncio.run(run())


def test_without_seq_the_newest_frame_is_used_as_before():
    async def run():
        async with client() as (ws, s):
            await observed_then_changed(ws, s)
            sent, out = await answer(ws, asyncio.create_task(s.call("act", lines=["click 105 18"])))
            assert sent and "ok" in out[-1]

    asyncio.run(run())


def test_a_seq_never_shown_is_refused():
    async def run():
        async with client() as (ws, s):
            with pytest.raises(ValueError, match="stale_target"):
                await s.call("act", lines=["click 105 18"], seq=999)

    asyncio.run(run())
