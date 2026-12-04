"""드래그 미리보기 캐시(플레이어의 frame_cache)에 네이티브 프레임을 넣고 꺼내는 규칙 — Qt·PyObjC 없음 (과제 9, 2026-12-04).

왜: 네이티브 프레임(색을 켠 H.264·ProRes — IOSurface 위 BGRX, frame_handles.NativeFrameArray)은 예전에는 캐시에 넣지 않아(copy() 4K 33MB를
피하려고) 지나간 구간을 다시 끌 때마다 다시 디코드했다 — H.264(long-GOP)는 뒤로 갈 때마다 리더 재시작(키프레임부터)으로 칸마다 0.23~0.35초,
2.2.1의 cv2 길(RGB 복사본을 캐시)은 약 0.01초(사용자 보고 '드래그 퍼포먼스가 떨어졌네'; ProRes도 같이 — 사용자 결정).

규칙: 넣는 것은 copy()가 아니라 **같은 객체**(손잡이째 — 픽셀 접근 0). 손잡이를 쥔 동안 그 표면은 VideoToolbox 풀로 돌아가지 않고 풀이 새 표면을
만들므로(누수 아님 — 놓으면 돌아감) 장수 한도(플레이어의 cache_size)와 함께 표면 바이트 한도 NATIVE_DRAG_CACHE_BYTES — 1080p(8.3MB/장)는
50장(415MB)이 먼저, 4K(33.2MB/장)는 32장. 넘으면 **가장 오래 전에 쓴 것**(넣었거나 꺼낸 — dict 순서)부터 놓음. cv2 프레임의 규칙(복사본,
가장 작은 번호부터 — 2.2.1 그대로)은 플레이어(player_playback.cache_frame)에 남음. 캐시를 비우는 곳(파일 열기·A 놓기·job 바꾸기·바꿔 끼우기·
창 닫기)은 플레이어의 clear_cache.
"""

from yesoncheck.frame_handles import BYTES_PER_PIXEL

NATIVE_DRAG_CACHE_BYTES = 1 << 30  # 캐시가 쥐는 네이티브 표면(BGRX)의 합 한도 — 1GiB (부를 때마다 모듈 값으로 읽음: 시험이 바꿔 끼움)


def put(cache, index, frame, handle, max_count):
    """네이티브 프레임 frame(손잡이 handle)을 cache(dict — 번호 → 프레임)의 index에 같은 객체로 넣음: 넣은 뒤 장수가 max_count 이하이고 표면 합이
    NATIVE_DRAG_CACHE_BYTES 이하가 되도록 가장 오래 전에 쓴 것부터 놓음(한도보다 큰 한 장이면 그 한 장만 남음)."""
    frame_bytes = handle.width * handle.height * BYTES_PER_PIXEL
    cache.pop(index, None)
    while cache and (len(cache) >= max_count or (len(cache) + 1) * frame_bytes > NATIVE_DRAG_CACHE_BYTES):
        del cache[next(iter(cache))]
    cache[index] = frame


def touch(cache, index):
    """캐시에서 꺼낸 index를 '가장 최근에 씀'으로 (dict 끝으로)."""
    cache[index] = cache.pop(index)
