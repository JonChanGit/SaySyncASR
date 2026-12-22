from types import SimpleNamespace
import numpy as np

class VAD:
    def is_speech(self, audio, rate):
        return bool(np.max(np.abs(np.frombuffer(audio,dtype='<i2')))>0)

class Diarizer:
    mode=(1,)
    def reset(self): pass
    def feed(self,audio):
        probs=np.zeros((max(1,len(audio)//320),4),dtype=np.float32)
        for slot in self.mode: probs[:,slot-1]=.9
        return SimpleNamespace(speaker_probs=probs)

class ASR:
    def __init__(self):self.calls=[]
    def transcribe(self,audio):self.calls.append(len(audio));return '示例文字'

class Separator:
    def separate(self,audio):return np.array([np.full(len(audio),.1,dtype=np.float32),np.full(len(audio),.2,dtype=np.float32)])

class Embedder:
    def embed(self,audio):
        vector=np.zeros(4,dtype=np.float32)
        vector[min(3,max(0,round(float(np.max(audio))*10)-1))]=1
        return vector

class Models:
    def __init__(self):
        self.asr=ASR();self.diarizer=Diarizer();self.separator=Separator();self.embedder=Embedder()

def signed_app(engine):
    """Protocol-only fixtures model a previously authenticated household."""
    from qwen_asr_server.app import create_app
    from qwen_asr_server.family import Family
    family = Family(":memory:")
    family.user = lambda req: {"id": 1}
    return create_app(engine, family=family)
