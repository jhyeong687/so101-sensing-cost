"""Independently audit packet structure, image metadata, time windows and branch handling."""
import base64
import csv
import hashlib
import io
import json
import re
import struct
from collections import Counter

import numpy as np
from PIL import Image

import probe as p


def pixels(raw):
    # Reject ancillary PNG chunks, including attached text, source paths and capture-time tags.
    pos=8
    assert raw[:8]==b"\x89PNG\r\n\x1a\n"
    chunks=[]
    while pos<len(raw):
        n=struct.unpack_from(">I",raw,pos)[0]
        chunks.append(raw[pos+4:pos+8])
        pos+=12+n
    assert pos==len(raw) and chunks[0]==b"IHDR" and chunks[-1]==b"IEND"
    assert set(chunks)<={b"IHDR",b"IDAT",b"IEND"}
    with Image.open(io.BytesIO(raw)) as im:
        assert im.mode=="L" and im.size==(90,257) and not im.info
        return np.array(im)


def verify_frames(message,wav,lo,gate):
    assert message["role"]=="user" and set(message)=={"role","content"}
    assert len(message["content"])==11 and message["content"][0]=={"type":"input_text","text":f"Decision time {gate:.2f} s."}
    image_hashes=[]
    for k in range(5):
        offset=lo+.25*k
        assert offset+.25<=gate and message["content"][1+2*k]=={"type":"input_text","text":f"Microphone acquisition {offset:.2f}–{offset+.25:.2f} s."}
        part=message["content"][2+2*k]
        assert set(part)=={"type","detail","image_url"} and part["type"]=="input_image" and part["detail"]=="high"
        header,encoded=part["image_url"].split(",",1)
        assert header=="data:image/png;base64"
        raw=base64.b64decode(encoded,validate=True)
        observed=pixels(raw)
        start=int(offset*48000)
        sample=wav[start:start+12000]
        frames=np.stack([sample[j:j+512] for j in range(0,len(sample)-511,128)])
        FFT=abs(np.fft.rfft(frames*np.hanning(512),axis=1)).T/128
        expected=np.uint8(np.clip((20*np.log10(np.maximum(FFT,1e-8))[::-1]+100)/100,0,1)*255)
        assert np.array_equal(observed,expected)
        image_hashes.append(hashlib.sha256(raw).hexdigest())
    return image_hashes


def main():
    index=p.load(p.INDEX)
    register=index["schedule"]
    assert len(register)==12
    cases={r["case"] for r in register}
    assert len(cases)==6
    assert Counter(register[i]["arm"] for i in range(0,12,2))=={"current":3,"stale":3}
    files=set()
    images=0
    for r in register:
        source=p.waveform(p.AUDIO/"wav"/r["source_wav"])
        for stage in ("first","second"):
            name=r[stage+"_file"]
            if name is None:
                assert stage=="second" and r["recorded_first"]=="release"
                continue
            packet=p.load(p.HERE/name)
            files.add(name)
            assert set(packet)=={"model","instructions","input","text","max_output_tokens","reasoning","store","service_tier"}
            assert packet["instructions"]==p.GOAL and packet["text"]["format"]["schema"]==p.SCHEMA
            messages=packet["input"]
            expected_first=verify_frames(messages[0],source,1.,2.25)
            images+=5
            if stage=="first":
                assert len(messages)==1
            else:
                assert len(messages)==3 and messages[1]=={"role":"assistant","content":'{"action":"hold"}'}
                actual=verify_frames(messages[2],source,2.25 if r["arm"]=="current" else 1.,3.50)
                assert (actual==expected_first)==(r["arm"]=="stale")
                images+=5
            plain=json.dumps(packet).replace(r"\/","/")
            assert not any(field in plain for field in ("2026191100","2026191101","source_wav","seed","/Users/","stiffness","correct_second","private-index","file://","\.wav"))
            assert p.digest(packet)==r[stage+"_sha256"]==hashlib.sha256((p.HERE/name).read_bytes()).hexdigest()
    empty,step=p.evaluate(index,[])
    assert empty["finished"]==0 and empty["sequence_accuracy"] is None and empty["complete_pairs"]==0
    fixed=[]
    while True:
        res,nxt=p.evaluate(index,fixed)
        if nxt is None: break
        record,stage=nxt
        fixed.append(dict(slot=record["slot"],stage=stage,request_sha256=record[stage+"_sha256"],response={"action":"hold"}))
    assert res["off_recorded_branch"]==4 and res["finished"]==12
    target=next(r for r in register if r["second_file"])
    invalid=dict(slot=target["slot"],stage="first",request_sha256=target["first_sha256"],response={"action":"release"})
    wrong=dict(slot=target["slot"],stage="second",request_sha256=target["second_sha256"],response={"action":"hold"})
    for bad in ([invalid,wrong],[dict(invalid,request_sha256="wrong")],[dict(invalid,response={"action":"retry"})]):
        try: p.evaluate(index,bad)
        except ValueError: pass
        else: raise AssertionError("Invalid response was accepted")
    scripted=p.load(p.HERE/"mock-responses.json")
    mock,_=p.evaluate(index,scripted)
    assert mock["responses"]==20 and mock["complete_pairs"]==6 and mock["off_recorded_branch"]==0
    assert mock["by_arm"]=={"current":{"complete":6,"correct":6},"stale":{"complete":6,"correct":4}}
    output=dict(physical_layouts=2,worlds=6,paired_slots=12,distinct_wire_json=len(files),verified_image_appearances=images,
                frame_pixels_match_original_STFT=True,unlabelled_png_metadata=True,acquisition_times_verified=True,
                stop_after_release_verified=True,unsupported_first_hold_flagged=True,rejected_wrong_hash_and_action=True,
                mock_roundtrips=mock["responses"],mock_by_arm=mock["by_arm"],actual_model_calls=0,actual_provider_receipts=0,
                actual_model_performance=None,actual_billed_usd=None)
    p.write(p.HERE/"verification.json",output)
    print(json.dumps(output,indent=2))


if __name__=="__main__": main()
