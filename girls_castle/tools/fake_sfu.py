"""A small stand-in for the Cloudflare Realtime SFU API, built on aiortc, for local end-to-end tests only."""
import asyncio, json, uuid, sys
from aiohttp import web
from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.contrib.media import MediaRelay

sessions = {}      # sessionId -> RTCPeerConnection
published = {}     # (sessionId, trackName) -> MediaStreamTrack
relay = MediaRelay()
log = []

async def new_session(request):
    sid = uuid.uuid4().hex
    pc = RTCPeerConnection()
    sessions[sid] = pc
    return web.json_response({"sessionId": sid})

async def tracks_new(request):
    sid = request.match_info["sid"]; pc = sessions[sid]; body = await request.json()
    tracks = body.get("tracks", [])
    if body.get("sessionDescription"):          # push local tracks: browser offers
        names = {t["mid"]: t["trackName"] for t in tracks if t.get("location") == "local"}
        @pc.on("track")
        def on_track(track):
            for tr in pc.getTransceivers():
                if tr.receiver.track is track and tr.mid in names:
                    published[(sid, names[tr.mid])] = track
                    log.append(("published", names[tr.mid]))
        await pc.setRemoteDescription(RTCSessionDescription(**body["sessionDescription"]))
        await pc.setLocalDescription(await pc.createAnswer())
        return web.json_response({"sessionDescription": {"type": "answer", "sdp": pc.localDescription.sdp},
                                  "tracks": [{"mid": m, "trackName": n} for m, n in names.items()]})
    out = []                                    # pull remote tracks: SFU offers
    for _ in range(50):                         # the publisher's track may arrive a moment after its push
        if all((t["sessionId"], t["trackName"]) in published for t in tracks): break
        await asyncio.sleep(0.1)
    senders = []
    for t in tracks:
        src = published.get((t["sessionId"], t["trackName"]))
        if not src:
            out.append({"trackName": t["trackName"], "errorCode": "not_found"}); continue
        senders.append((t, pc.addTrack(relay.subscribe(src))))
    await pc.setLocalDescription(await pc.createOffer())
    for t, sender in senders:
        mid = next(tr.mid for tr in pc.getTransceivers() if tr.sender is sender)
        out.append({"mid": mid, "trackName": t["trackName"], "sessionId": t["sessionId"]})
    log.append(("pulled", [o.get("trackName") for o in out]))
    return web.json_response({"requiresImmediateRenegotiation": True, "tracks": out,
                              "sessionDescription": {"type": "offer", "sdp": pc.localDescription.sdp}})

async def renegotiate(request):
    pc = sessions[request.match_info["sid"]]; body = await request.json()
    await pc.setRemoteDescription(RTCSessionDescription(**body["sessionDescription"]))
    return web.json_response({})

async def close(request):
    pc = sessions[request.match_info["sid"]]; mids = {t["mid"] for t in (await request.json()).get("tracks", [])}
    for tr in pc.getTransceivers():
        if tr.mid in mids: tr.sender.replaceTrack(None)      # nothing more is sent on it
    return web.json_response({"tracks": []})

async def stats(request):
    return web.json_response({"sessions": len(sessions), "published": len(published), "log": log[-20:],
                              "states": [pc.connectionState for pc in sessions.values()]})

app = web.Application()
app.router.add_post("/v1/apps/{app}/sessions/new", new_session)
app.router.add_post("/v1/apps/{app}/sessions/{sid}/tracks/new", tracks_new)
app.router.add_put("/v1/apps/{app}/sessions/{sid}/renegotiate", renegotiate)
app.router.add_put("/v1/apps/{app}/sessions/{sid}/tracks/close", close)
app.router.add_get("/stats", stats)
web.run_app(app, host="127.0.0.1", port=int(sys.argv[1]) if len(sys.argv) > 1 else 5070, print=None)
