"""Restored v4 amplitude clues; never a speech/sound classifier."""
import array, math, wave

def valleys(path,lo,hi):
    with wave.open(str(path),'rb') as source:
        if source.getsampwidth()!=2 or source.getnchannels()!=1:return {'intervals':[],'status':'unsupported_pcm'}
        rate=source.getframerate();source.setpos(min(round(lo*rate),source.getnframes()))
        samples=array.array('h',source.readframes(round((hi-lo)*rate)))
    hop=max(1,round(rate*.02))
    db=[]
    for i in range(0,len(samples),hop):
        block=samples[i:i+hop]
        db.append(20*math.log10(max(1e-9,math.sqrt(sum((v/32768)**2 for v in block)/len(block)))))
    if not db:return {'intervals':[],'status':'empty_audio'}
    threshold=max(-48,min(-28,sorted(db)[round((len(db)-1)*.2)]+10))
    intervals=[];start=None
    for i,value in enumerate(db+[0.]):
        if value<threshold and start is None:start=i
        if value>=threshold and start is not None:
            a,b=start*hop/rate,min(hi-lo,i*hop/rate)
            if b-a>=.2:intervals.append([round(a,4),round(b,4)])
            start=None
    return {'intervals':intervals,'threshold_dbfs':round(threshold,3),'frame_seconds':hop/rate,
            'status':'amplitude_clues_only_not_verified_speech_silence'}


def prompt(data):
    return ('\nMeasured low-energy intervals on this excerpt clock: '+str(data['intervals'])+
        '. These amplitude valleys are listening clues, not verified speech gaps or mandatory boundaries. '
        'Listen before and after them: distinguish a genuinely stopped and restarted call from a brief '
        'articulatory pause within one continuous utterance. Music, impacts and reverberation may affect '
        'the measurements. Do not bridge a clearly audible interruption merely because the words form a sequence. '
        'Do not allocate words or split speech mechanically from these intervals.')
