"""Veyra game viewport from the local Auto-License gate, isolated from training."""
def _long_band(values,gap,np):
    edges=np.flatnonzero(np.diff(np.r_[False,values,False].astype('int8'))).reshape(-1,2)
    merged=[]
    for a,b in edges:
        if b-a<2:continue
        if merged and a-merged[-1][1]<=gap:merged[-1]=(merged[-1][0],int(b))
        else:merged.append((int(a),int(b)))
    return max(merged,key=lambda p:p[1]-p[0],default=(0,0))

def _find_viewport(grey,np):
    h,w=grey.shape
    spans=[]
    for x in np.linspace(.03,.85,17):
        band=grey[:,int(x*w):int((x+.032)*w):3]
        a,b=_long_band((band>6).mean(axis=1)>.18,max(4,round(.028*h)),np)
        if b-a>.24*h:spans.append((a,b))
    if len(spans)<4:return None
    top,bottom=np.median(spans[:10],axis=0).round().astype(int).tolist()
    votes=sum(abs(t-top)<.045*h and abs(b-bottom)<.08*h for t,b in spans)
    if votes<4:return None
    widths=[]
    for y in np.linspace(.15,.83,7):
        a=top+round((bottom-top)*y)
        band=grey[a:a+max(4,h//40):2,:]
        left,right=_long_band((band>6).mean(axis=0)>.18,max(5,w//65),np)
        if left<.16*w and right-left>.3*w:widths.append((left,right))
    if len(widths)<3:return None
    left,right=np.median(widths,axis=0).round().astype(int).tolist()
    if top>.03*h and bottom<.98*h:
        # Persistent side controls above and below a letterboxed capture identify its right edge.
        bars=np.vstack((grey[2:max(3,int(.65*top)):2],grey[min(h-4,bottom+int(.6*(h-bottom))):h-2:2]))
        panel,_=_long_band((bars>6).mean(axis=0)>.75,w//60,np)
        expected=round((bottom-top)*16/9)
        if panel>.34*w and abs(panel-left-expected)<.13*expected:
            right=left+expected if 0<=panel-left-expected<.032*expected else panel
        elif abs(right-left-expected)>.075*expected:right=min(w,left+expected)
    width=right-left
    height=round(width*9/16)
    if abs(height-(bottom-top))>.135*height:
        width=round((bottom-top)*16/9);height=bottom-top
    elif abs(top-(h-bottom))<.12*h:top=(h-height)//2
    top=max(0,min(h-height,top))
    box=(w,h,top,top+height,left,width)
    return box if _validate_viewport(grey,box,np) else None

def _validate_viewport(grey,box,np):
    w,h,t,b,x,width=box
    if grey.shape!=(h,w) or not (0<=t<b<=h and 0<=x<x+width<=w and width>.30*w):return False
    if abs(width/(b-t)-16/9)>.05:return False
    inside=grey[t:b:6,x:x+width:6]
    if (inside>6).mean()<.28:return False
    top_skip=min(t,max(36,int(.055*h)))
    for region in (grey[top_skip:t:5,x+4:x+int(.65*width):6],grey[b:h-2:5,x+4:x+int(.65*width):6]):
        if region.shape[0]>3 and (region>6).mean()>.45:return False
    return True


def main(hwnd):
    import sys
    import queue
    import threading
    import base64
    import cv2
    import numpy as np
    from windows_capture import WindowsCapture
    capture = WindowsCapture(window_hwnd=hwnd, cursor_capture=False, draw_border=False)
    request = threading.Event()
    frames = queue.Queue(maxsize=1)

    @capture.event
    def on_frame_arrived(frame, capture_control):
        if request.is_set() and not frames.full():
            request.clear()
            frames.put_nowait(frame.frame_buffer[:, :, :3].copy())

    @capture.event
    def on_closed():
        request.clear()

    control = capture.start_free_threaded()
    try:
        for cmd in sys.stdin.buffer:
            if cmd.strip() != b"read":
                break
            request.set()
            try:
                image = frames.get(timeout=1.15)
            except queue.Empty:
                print("empty", flush=True)
                break
            grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            box = _find_viewport(grey, np)
            if box:
                _, _, top, bottom, left, width = box
                image = image[top:bottom, left:left+width]
            if image.shape[1] > 1920:
                image = cv2.resize(image, (1920, round(image.shape[0]*1920/image.shape[1])),
                                   interpolation=cv2.INTER_AREA)
            ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 96])
            if not ok:
                break
            sys.stdout.buffer.write(base64.b64encode(encoded)+b"\n")
            sys.stdout.buffer.flush()
    finally:
        if not control.is_finished():
            control.stop()

if __name__ == "__main__":
    import sys
    main(int(sys.argv[1]))

