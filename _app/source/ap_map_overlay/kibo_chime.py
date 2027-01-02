"""Short local notification tone. One lazy worker, no audio files or volume changes."""
from functools import lru_cache
import io, math, struct, wave, logging, threading, time, os, tempfile
from pathlib import Path

@lru_cache(maxsize=1)
def _build_kibo_chime_wav() -> bytes:
    """Synthesize a gentle two-note crystal chime (E6 -> B6) instead of a Windows alert sound."""
    rate = 22050
    duration_s = 0.36
    total = int(rate * duration_s)
    notes = ((0.0, 0.22, 1318.51, 0.16), (0.09, 0.27, 1975.53, 0.14))
    samples = bytearray(total * 2)
    for i in range(total):
        t = i / rate
        val = 0.0
        for start, length, freq, amp in notes:
            dt = t - start
            if 0.0 <= dt < length:
                attack = min(1.0, dt / 0.008)
                decay = math.exp(-dt * 10.5)
                tone = (math.sin(2.0 * math.pi * freq * dt)
                        + 0.25 * math.sin(2.0 * math.pi * freq * 2.0 * dt))
                val += amp * attack * decay * tone
        clipped = max(-0.95, min(0.95, val))
        struct.pack_into("<h", samples, i * 2, int(clipped * 32767))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(samples)
    return buf.getvalue()



def load_sound_enabled(path):
    try:
        with Path(path).open("rb") as stream:raw=stream.read(9)
        return raw.strip()!=b"off"
    except OSError:return True

def save_sound_enabled(path,enabled):
    path=Path(path);tmp=None
    try:
        with tempfile.NamedTemporaryFile("wb",dir=path.parent,prefix="kibo-sound.",delete=False) as stream:
            tmp=Path(stream.name);stream.write(b"on" if enabled else b"off")
        os.replace(tmp,path)
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)

def play_memory():
    # Python 3.12 only supports synchronous memory playback. The worker,
    # not the detector or GUI, waits for the short wave to complete.
    import winsound
    winsound.PlaySound(_build_kibo_chime_wav(),winsound.SND_MEMORY|winsound.SND_NODEFAULT)

class KiboChime:
    def __init__(self,play=play_memory,clock=time.monotonic):
        self.play=play;self.clock=clock
        self._condition=threading.Condition()
        self._thread=None;self._pending=None;self._busy=False;self._closed=False
        self._last=-float("inf");self._last_error=-float("inf")
    def request(self,allowed=lambda:True):
        if not allowed():return False
        with self._condition:
            now=self.clock()
            if self._closed or self._busy or now-self._last<1.0:return False
            self._pending=allowed;self._busy=True;self._last=now
            if self._thread is None:
                self._thread=threading.Thread(target=self._run,name="StarAtlasKiboChime",daemon=True)
                try:self._thread.start()
                except RuntimeError:
                    self._thread=None;self._pending=None;self._busy=False
                    logging.getLogger(__name__).warning("Kibo chime worker unavailable")
                    return False
            self._condition.notify()
            return True
    def _run(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda:self._closed or self._pending is not None)
                if self._closed:return
                allowed,self._pending=self._pending,None
            try:
                if allowed():self.play()
            except Exception as error:
                now=self.clock()
                if now-self._last_error>=60:
                    self._last_error=now
                    logging.getLogger(__name__).warning("Kibo chime failed: %s",error)
            finally:
                with self._condition:
                    self._busy=False
                    self._condition.notify_all()
    def close(self):
        with self._condition:
            self._closed=True;self._pending=None;self._condition.notify_all()
            worker=self._thread
        if worker is not None and worker is not threading.current_thread():
            worker.join(.6)
            return not worker.is_alive()
        return True

_player=KiboChime()

def request_kibo_chime(allowed=lambda:True):
    return _player.request(allowed)

def close_kibo_chime():
    return _player.close()
