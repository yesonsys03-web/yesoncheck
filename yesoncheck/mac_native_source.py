"""네이티브(VideoToolbox) 프레임 소스: AVAssetReader가 ProRes를 IOSurface가 받친 32BGRA CVPixelBuffer로 디코드하고, 그 메모리 위의
배열을 cv2.VideoCapture 자리에 꽂는 캡처(NativeVTCapture — movie_pipe_source.FFmpegPipeCapture와 같은 계약)로 내준다. CPU 픽셀 일이
없다: 읽기 스레드는 copyNextSampleBuffer → 읽기 잠금 → 배열 씌우기 → 큐에 넣기만 하고, read()는 큐·링에서 꺼내 그대로 준다(복사·색
변환·tobytes 없음). 프레임은 frame_handles.NativeFrameArray — (높이, 너비, 4) uint8 BGRX 읽기 전용 뷰([..., :3]이 BGR, 넷째 채널은
알파로 읽지 말 것), .native가 NativeHandle(IOSurface 포인터·크기·프레임 번호·keepalive)이고 whole_surface_handle(frame)이 그 손잡이를
돌려준다(GPU 쪽이 표면을 복사 없이 질감으로 씀).

판정은 하지 않는다: 어느 파일을 이 캡처로 열지는 mac_native_gate(토글·재생 디코더 캐시·macOS·HDR이 아닌 ProRes)를 본 플레이어가 정한다
(시험은 게이트 없이 아무 크기의 클립이나 직접 연다). PyObjC는 함수 안(_pyobjc — 잠금 아래 한 번)에서만 불러온다: 이 모듈은 PyObjC가
없는 Windows(와 Mac lock을 설치하지 않은 소스 환경)에서도 import된다(빌드의 모듈 검사·플레이어의 지연 분기). 두 스레드가 처음으로 동시에 PyObjC 프레임워크를
import하면 멈춘 일이 있어(Stage 0 디코드만 측정의 두 리더) 잠금 아래에서 부른다.

계약 (cv2와 같음 — FFmpegPipeCapture 설명과 같은 낱말): read()는 다음 프레임을 주고 pos를 1 올림. 끝에서는 (False, None)이고 pos는
그대로 — 단 받은 수가 nb_frames와 맞을 때만 끝이다. get(CAP_PROP_POS_FRAMES)는 다음에 읽을 번호(set이 기록한 목표가 있으면 그 값),
FPS는 float(avg)(cv2·파이프와 같은 출처 — AVFoundation의 nominalFrameRate가 아님), FRAME_COUNT는 nb_frames, 크기는 probe 값, 그 밖의
속성은 0.0. release한 캡처·죽은 캡처는 isOpened False, read (False, None), get 0.0, set False. 파이프와 달리 내주는 프레임은 새 복사본이
아니라 읽기 전용 원본이다 — 링에서 다시 내줄 때도 같은 객체(쓰기는 ValueError라 호출자가 고칠 수 없음).

번호: 프레임 번호는 받은 순서가 아니라 PTS에서 — round((PTS − 트랙 시작) × r)(트랙 시작 = 0번 그림의 시각 — 영상이 늦게 시작하는
파일(빈 첫 편집)은 첫 비어 있지 않은 segment의 시작, _Movie), r은 probe의 정확한 분수 r_frame_rate이고 뺄셈·곱셈은
CMTime의 value/timescale을 Fraction으로 그대로(_frame_index — 프레임마다 따로 계산하므로 쌓이는 오차가 없고, 시간 단위가 600처럼 PTS를
반올림해 둔 파일도 ±0.5틱이 반올림 안에 듦). 리더가 주는 번호는 시작 번호부터 +1씩 빈틈 없이 이어져야 하고 어긋나면(빠짐·겹침·넘침)
죽음 — 번호를 믿을 수 없는 프레임을 내주지 않는다. EOF 불변식: 정상 끝은 '받은 장 수 == nb_frames'에서 리더가 끝났을 때뿐이다 — 일찍
끝나면(파일이 probe보다 짧음·잘림) 조용한 EOF가 아니라 죽음 + 기록, 넘쳐도 죽음 (재시작한 리더는 시작 번호부터 세므로 기준이 저절로 맞음).

탐색은 지연(lazy): set은 목표만 기록하고(0~count로 자르고 소수 버림, NaN·무한은 0), 다음 read()가 목표 n으로 — ⓪ 4K H.264 보관
(start_memory_cache로 켬 — 아래 '메모리'; 없으면 이 단계가 없음)에 n이 있으면 맨 앞에서 그 프레임(같은 객체)을 내주고 pos만 한 칸 옮김
(_read_from_store — _seek_mutex 밖, _lock만: 미리 띄우기가 4K H.264 리더를 세우는 0.2~1.2초 동안에도 보관의 프레임은 기다림 없이; 리더·링·
빠른 탐색 상태는 건드리지 않아 보관 밖의 다음 read는 아래 규칙이 고름) — 단 리더가 바로 그 번호에 서 있고(스트림 위치 == n) 보관이
n부터 파일 끝까지 이어지지 않으면 보관에 있어도 ①로 리더가 내줌(h264_cache_rules.serve_from_store — 멈췄다 다시 재생·연 직후 재생에
2.3.0에 없던 리더 재시작을 넣지 않게: 보관에서 내주면 리더를 보관 끝으로 다시 세워야 함; 파일 끝까지 다 있으면 리더가 필요 없으므로
보관에서), 아니면 스트림 우선(파이프와
같은 순서): ① n == 스트림 위치(리더가 다음에 줄 번호) → 리더에서 꺼내 내줌 ② 링(최근 리더에서 꺼낸 keep_behind장 — keep_behind_for)에 있음 → 그
프레임 ③ 스트림 위치 < n ≤ 스트림 위치 + NATIVE_SEEK_FORWARD_MAX → 큐·리더에서 꺼내 버린 뒤 ①(버린 것도 링에) ④ 그 밖 → 리더 재시작:
그 프레임 시각부터 timeRange로 새 AVAssetReader. 재시작 시작 번호 = n − K — 앞으로(n > 스트림 위치)는 K = 0(목표에서 바로 — 앞으로
끄는 슬라이더가 느려지지 않게), 뒤로(n < 스트림 위치)는 K = min(keep_behind, n)(파이프의 '뒤로 재시작 미리 채우기'와 같은 규칙,
Ruling 11 ①): 목표 8장 앞에서 띄워 그 장들을 꺼내 버리며 링에 보관하므로 이어지는 ←가 링에서 나온다 — 링은 8장 FIFO라 착지 뒤 링은
n − 7..n이고 ←는 8번에 한 번만 재시작(스파이크는 ←마다 재시작이었음, M1 4K 43~75ms). 재시작은 링을 비운다(링은 늘 리더에서 최근 꺼낸
연속 구간). set(count)처럼 끝 자리로의 먼 탐색은 리더를 띄우지 않고 곧바로 끝(False, None)이다. 재시작 비용(Ruling 8): 이 Mac·M1 정상
상태 ≈24ms(프로세스의 첫 재시작만 ≈190ms) — 그래서 링 8장만 두고 파일 전체 보관은 하지 않는다.

빠른 탐색 (start_fast_seek로 켬 — 부품 mac_seek_fetcher.SeekFetcher, 길 고르기는 mac_fast_seek.route): 부품이 준비(ready)되면 read의 길이
하나 더 생긴다 — ①·②는 그대로 먼저, 명시한 목표(set 뒤의 read)가 스트림·링 밖이면 앞으로 24장 창 안이어도 부품에서 꺼냄(GUI 스레드에서
동기 — 4K 이동 중앙 7ms 안팎, 같은 n이면 부품이 쥔 그림), 그 바로 뒤의 이어 읽기(재생·→ 없이 read)가 스트림·링 밖이면 리더를 그 번호에서
K = 0으로 재시작(뒤로 미리 채우기 없음 — 재생은 늘 리더가 함, 부품은 재생 중 아무것도 디코드하지 않음). 부품 이동 뒤 PREP_QUIET_S(0.25초)
동안 새 부품 이동이 없으면 짧은 스레드가 리더를 다음 장에 미리 띄움(아래 '스레드') — 그러면 Play의 첫 장이 재시작을 기다리지 않음.
끝 자리(n ≥ 장수)는 지금처럼 캡처가 먼저 봄. 부품이 없거나 준비 전·실패·멈춤이면 길은 지금 그대로(글자 그대로 같은 코드). 정책은 코덱별
(mac_fast_seek.FETCH_POLICY — ProRes는 부품 "fetch", H.264는 섞기 "mixed": 스트림보다 앞으로 24장 안은 리더가 꺼내 버리고, 마지막으로 보인
번호에서 한 장 뒤로(←·느리게 뒤로)는 지금 길(링·미리 채우는 재시작), 그 밖의 앞으로는 리더를 그 자리에 K = 0으로 다시 세우고(부품 이동 바로 뒤
두 장 이하의 첫 앞으로 — 손 떨림 — 만 부품), 뒤로 두 장 넘게는 부품 — 규칙은 mac_fast_seek.route ⑥, 마지막으로 보인 번호는 set이 그 앞 위치(get(POS_FRAMES))를 적어 둔 것 − 1). 실패(부품을 만들지 못함·준비 한도·표시 시각이 n이 아님·꺼내기
한도·부품 안의 어떤 예외): 그 요청은 지금 길로 정확한 프레임을 내주고, 부품을 닫고, 기록(stderr)에 사유 전문 + 트레이스백, 오류 창은
그 파일이 이 프로세스에서 처음일 때만(전달자 — Qt 루프), 그 파일은 이 프로세스에서 다시 시도하지 않음(mac_fast_seek.mark_failed).

리더 churn (Ruling 11 ②): 재시작은 옛 리더를 먼저 멈추고 — 옛 읽기 스레드가 하던 한 장을 마친 뒤 스스로 cancelReading하고 리더 참조를
놓고 끝나기를 기다린 '뒤에'(보통 한 장 디코드 이하) — 새 리더를 만든다: 같은 애셋의 리더 둘이 겹쳐 돌지 않는다. 리더는 만든 뒤 읽기
스레드만 만진다 — 다른 스레드가 cancelReading하면 그때 copyNextSampleBuffer 안에 있던 읽기 스레드가 AVFoundation 안에서 죽는다(이 Mac
실측 SIGSEGV: 재시작 연타 2,000번에서 확률적으로 — faulthandler로 copyNextSampleBuffer 안). M1 1회차에서는 23번째 재시작 뒤 재생 중
AVAssetReader가 status failed -11821 "Cannot Decode"(NSOSStatus -12137)로 죽었는데(내부 records/2026-11-03-mac-native-playback/m1-logs/
yesoncheck_20261104_13175.log), 이 Intel Mac에서는 재현되지 않았다 — 이 캡처로 320×180 60장에서 먼 점프 2,000번·1초에 10번 뒤로 한 칸
100번·처음부터 끝까지 5번(재시작 1,894번), 실파일 4K 4444(FL_106_A001, 334장)에서 먼 점프 300번·1초에 10번 뒤로 120번·끝까지 3번(재시작
319번); 스파이크 캡처 그대로(누수 있음·←마다 재시작)도 M1 순서(재생 → ← 연타 → 처음으로 → 재생)로 4K·작은 4444 둘 다 통과. 그래서
재시도 없이 죽음(B 방식)으로 둔다 — M1의 실패는 그날 함께 돈 샘플 버퍼 누수(아래 — 16GB 기계에서 83GB)로 VideoToolbox 쪽 메모리·IOSurface가
바닥난 것과 겹쳐 있었다; 고친 뒤 M1에서 다시 보면 확실해진다.

샘플 버퍼 누수 (Ruling 13 — M1 83GB): AVAssetReaderOutput.copyNextSampleBuffer는 Copy 규칙(+1)으로 CMSampleBuffer를 돌려주는데 PyObjC
12.2.2의 메타데이터에 이 셀렉터의 already_cfretained가 없어 PyObjC가 +1을 갚지 않았다 → 샘플마다 참조 하나가 영원히 남아 CVPixelBuffer →
IOSurface를 붙잡고, VT 풀이 표면을 돌려받지 못해 장마다 새 표면을 만듦(320×180 300장에서 서로 다른 표면 300개, 4K 한 장 33.2MB). 고침은
_pyobjc()가 첫 리더 전에 한 번 거는 registerMetaDataForSelector 한 줄(기반 클래스 AVAssetReaderOutput — AVAssetReaderTrackOutput에도
적용). 호출처마다 CFRelease를 더하지 말 것: 호출처가 하나라도 빠지면 다시 새고, 나중 PyObjC가 메타데이터를 넣으면 이중 해제(크래시)가
된다 — 메타데이터 등록은 같은 값을 다시 넣는 것이라 그때도 무해. 고친 뒤에는 손잡이가 죽는 즉시 버퍼가 VT 풀로 돌아가 다음 프레임에
다시 쓰인다 — 손잡이 없이 이 메모리를 가리키는 것(원시 memoryview·포인터)을 밖에 내주면 누수 대신 엉뚱한 픽셀이 된다. 그래서 바탕
memoryview는 wrap_native에만 넘기고(뷰의 .base 사슬이 손잡이 → keepalive를 붙듦), GL은 묶은 표면의 손잡이를 다 쓸 때까지 쥘 것.

keepalive와 수명: 손잡이의 keepalive는 _LockedBuffer(CVPixelBuffer 하나의 읽기 잠금 주인) — 이 객체가 사라질 때(참조 계수만으로, gc
없이) CVPixelBufferUnlockBaseAddress(ReadOnly) 뒤 버퍼 참조를 놓는다. 배열은 쥐지 않는다(배열 → _SurfaceBuffer → 손잡이 → 주인 → 버퍼,
한 방향 — 순환 없음). 캡처의 메모리(4K BGRA 33.2MB/장 — 모두 VideoToolbox의 IOSurface, 앱 RSS에는 0으로 잡힘): 선읽기 큐
NATIVE_READAHEAD 4장 + 링 keep_behind장(ProRes 8 — H.264는 keep_behind_for: 1080p 24·4K 16) + 읽기 스레드가 손에 든 1장 ≈ 4K ProRes 13장 ≈ 430MB,
호출자가 쥔 프레임(플레이어의 frame_a·드래그 미리보기 캐시 — native_drag_cache)은 따로. 빠른 탐색 부품을 켜면 AVPlayer 하나(디코더를
열어 둔 채)와 부품이 쥔 마지막 한 장(출력은 표면 2~3개를 돌려 씀 — 4K 33.2MB/장)이 더해짐 — 이것도 VideoToolbox 쪽.
4K H.264 보관(native_frame_store.NativeFrameStore — 대상은 h264_cache_rules.target_reason, 켬은 mac_h264_cache.active())은 번호 → 프레임을
손잡이째 쥐고(장당 frame_bytes = bytesPerRow × 높이, 행 패딩 포함) 몫(물리 RAM × 비율 ÷ 살아 있는 보관 수 — 장부 REGISTRY)만큼만 둠.
그 표면도 VideoToolbox 쪽(wired)이라 앱 RSS에 잡히지 않으므로 보관이 스스로 셈(held_bytes). 리더에서 꺼낸 프레임도 창·몫 안이면
보관에 들어감(STORE_READER_FRAMES — _pull), 창은 이어 읽기(재생)가 내준 자리를 따라감(read — store.rewindow_if_needed: 창 모드에서
방금 본 프레임이 보관에 남고 먼 뒤는 놓임 — 한 번에 창의 1/4 안팎, 놓는 일은 놓기 스레드가(아래 '놓기'); 명시 이동의 새 창은 쉬는 때 채움기가).
링·선읽기 몫과 ffmpeg 방식 캐시의 예산과는 따로 셈. 창의 빈 곳은 채움기
(native_cache_filler.CacheFiller — 보관마다 하나, 스레드 native-vt-fill-<이름>, _track)가 이 프로세스의 네이티브 read가 쉬는 동안에만 재생과
따로 연 자기 애셋·리더(_fill_session_factory)로 가까운 뒤쪽부터 채움 — _seek_mutex·_lock을 잡지 않고 캡처를 쥐지 않음(그 모듈 설명).
채움 리더의 선읽기 4장·손에 든 1장(4K 약 166MB)이 쉬는 동안 더해짐(VideoToolbox 쪽). 연 뒤 파일이 바뀌면(다시 렌더링 — 캡처가 연 때의
모습 self._opened와 견줌): 채움 공장은 세션을 띄우지 않고(_FillSessions — 보관에 두 판이 섞이지 않게), 쥐는 동안의 감시(채움 스레드 —
_change_probe)가 보관을 비우고 멈춤 → 그 뒤 읽기는 리더 길이라 아래 '실패 처리'의 '다시 쓰였습니다' 알림 길을 탐(끝 검토 I-6).
같은 파일을 다시 열면 넘겨받음(2026-12-09 — native_store_handover): open_file이 이 캡처를 새 캡처로 바꿔 끼우며 놓기 직전에
park_memory_cache(새 캡처)를 부르면, 열쇠(memory_handover_key — 경로·연 때 모습·장수·크기·한 장 바이트·번호 속도·코덱)가 같고 보관이 살아
있고 안전장치로 멈추지 않았을 때만 보관을 닫지 않고 맡김 — _lock 안에서 보관·채움기·GC 길을 한꺼번에 떼고, _lock 밖에서 GC 길을
detach(옛 캡처가 나중에 GC돼도 넘긴 보관을 닫지 않게)·채움기 stop(기다리지 않음)·맡김 자리에 둠. 새 캡처의 start_memory_cache는 새로
만들기 전에 같은 열쇠의 맡김을 꺼내(native_store_handover.SLOT.take) 그 보관을 씀 — 장부에는 이미 올라 있어 다시 올리지 않고, 위치를 이
캡처의 자리로 적은 뒤(note_position — 창 모드면 창은 기존 규칙(rewindow)대로 따라감) 새 채움기를 옛 채움기 스레드가 끝난 뒤 돌게(after —
채움기 둘이 한 보관에 함께 넣지 않게) 띄움; 채움기는 빈 곳만 채움(모자란 장만). 기록은 만들기 줄 대신 `이어받음: <장수>장 <GB> — <파일>`.

실패 처리 (B 방식 — 스펙 §5.3, 파이프와 같은 모양): NativeCaptureError(원인·파일)는 열 때만(생성자·open_native_capture) — AVFoundation이
못 읽는 파일, 크기가 probe와 다름, 리더를 시작하지 못함, 첫 프레임이 NATIVE_READ_TIMEOUT_S 안에 안 옴·번호가 0이 아님, PyObjC 없음.
그 뒤의 read·get·set은 예외를 내지 않는다 — 도중 실패(리더 status failed·읽기 스레드 예외, 번호 어긋남, NATIVE_READ_TIMEOUT_S 동안
프레임 없음, 일찍 끝남·넘침, 재시작할 때 옛 리더가 그 한도 안에 멈추지 않음·새 리더를 시작하지 못함)는 큐에 남은 정상 프레임을 다 준 뒤 드러나고, 그때 캡처가 스스로 '죽음':
(죽은 cv2 캡처의 겉모습 — read (False, None)·isOpened False·get 0.0·set False, is_dead True) 링·큐를 비우고 리더를 멈춤(읽기 스레드가 cancelReading) →
기록(stderr)에 즉시 한 번(원인 — 읽기 스레드의 트레이스백이 있으면 그 전문 — 과 읽던 곳의 호출 스택) → 오류 창은 Qt 루프에서 한 번
(movie_pipe_source의 전달자 _window_relay를 같이 씀 — 큐드 연결이라 재생 타이머 슬롯 안에서 모달을 열지 않음; QApplication이 없으면
기록만). 창 글의 끝 줄은 탈출구 안내(native_escape_hint() — YESONCHECK_MAC_NATIVE=off, H.264면 색 설정 끄기도). 죽은 뒤의 read는 다시 알리지 않는다.

스레드: read()는 한 번에 한 스레드만 부른다(GUI — 파이프와 같은 계약). get·set·release는 다른 스레드에서 불러도 된다: 캡처의 상태
(_session·_finalizer·_pos·_stream_pos·_ring·_target)는 _lock이 지키고, read()는 프레임을 기다리는 동안과 리더를 띄우는 동안 _lock을
잡지 않는다 — 다른 스레드의 release가 기다림을 깨워 끝낼 수 있다(그 read는 (False, None), 실패 아님). 죽음 전이는 '_session이 아직 그
세션일 때 None으로 바꾼 쪽'만 하므로 한 번뿐. 읽기 스레드는 데몬이고 캡처를 붙잡지 않는다(세션만 — 리더·출력·영상 정보·큐). release
없이 버려진 캡처의 리더는 weakref.finalize가 멈춘다(재시작하면 새 세션으로 다시 등록하고 옛 것은 불러서 끝냄).
빠른 탐색: _seek_mutex는 read 전체와 미리 띄우기 스레드(native-vt-prep-<n> — 짧게 사는 데몬, 캡처를 weakref로만 쥠, 본문 전체를 막아
예외는 기록 + 트레이스백)가 함께 잡는다 — 미리 띄우기의 리더 재시작이 read의 재시작·꺼내기와 겹치지 않고(같은 애셋의 리더 둘이 겹치지
않게, 재시작 중 read가 세션을 잃지 않게) 부품이 꺼내는 중에도 시작되지 않음(겹치면 부품이 1.3~1.9배 느려짐 — 스파이크). 미리 띄우기가
그 잠금을 쥐는 시간은 옛 리더가 하던 한 장을 마칠 때까지 + 새 리더 시작이고, 옛 리더가 막 띄운 채 첫 장을 디코드 중이면 그만큼 길며 새
리더의 첫 장 대기는 다음 스트림·버리기 read로 옮겨 감(mac_fast_seek 설명 ⑥ 끝). 잡은 뒤 아직 그
자리(pos == n)이고 스트림이 n이 아닐 때만 재시작(_restart_stream — K = 0, pos는 건드리지 않음). 새 부품 이동·멈춤·release·죽음은 예약을
취소. 부품(AVPlayer)은 만든 스레드(GUI)에서만 닫는다: 다른 스레드의 stop_fast_seek(죽음은 읽기·미리 띄우기 스레드에서도 옴, release는
다른 스레드에서도 됨)는 부품을 떼어 놓기만 하고(그 뒤로 쓰지 않음) 만든 스레드의 다음 호출(read·get·set·release·stop_fast_seek·
fast_seek_state)이 닫는다. 놓는 차례(release·죽음): 세션 → 부품 → 링 → 보관(stop_memory_cache — _lock 안에서는 참조만 떼고 닫기는
_lock 밖: 손잡이가 놓일 때의 해제 코드가 캡처의 잠금 안에서 돌지 않게; 링이 먼저인 까닭은 release 설명). release 없이 버려진 캡처의
보관은 weakref.finalize가 _close_memory_cache — 채움기 stop + store.close(캡처를 쥐지 않음 — 장부에서 빠져 남은 보관의 몫이 다시 나뉨;
atexit은 세션의 GC 길과 같은 기본).
놓기(보관이 뺀 프레임 — 측정 뒤 2026-12-05): 보관이 닫히거나(release·죽음·끔·GC) 창을 다시 잡거나(재생·쉬는 때) 몫이 줄거나 안전장치가
놓을 때 뺀 프레임은 부른 스레드에서 놓지 않고 _dispose_frames가 짧은 데몬 스레드(native-vt-dispose-<장수>, _track)에 넘겨 한 장씩
놓음(장마다 GIL을 내줌) — 4K 한 장을 놓는 데 약 2ms라 GUI 스레드에서 놓으면 꽉 찬 보관(540장)의 넘기기·종료가 1.1초 늘고 창을 다시
잡는 재생 틱이 100ms를 넘었음(그 함수 설명). release()는 놓기를 기다리지 않고, 앱이 끝날 때는 등록부가 기다림. 보관 조회는 read 안이지만 _seek_mutex 밖(_lock → 보관의 잠금
차례 — 보관은 캡처를 부르지 않음). 모든 read는 프로세스 시계 NATIVE_READS(movie_pipe_source._ReadClock)를 enter/leave.
끝날 때: 읽기·미리 띄우기 스레드는 만들 때 모듈 등록부(_track — 약한 참조, 끝난 것은 저절로 빠짐)에 들어가고, 앱이 끝날 때만
app.finish_native_threads가 join_background_threads로 한도까지 기다림(release()는 그대로 기다리지 않음) — 인터프리터 정리 중에 이 스레드가
PyObjC 호출 안에서 파이썬으로 되돌아오면 프로세스가 죽으므로(2026-12-04).
옮겨 두기(4K H.264 보관): 보관에서 n을 내주면(_read_from_store) h264_cache_rules.park_at이 고른 자리(보관 끝 = n 다음으로 보관에 없는
첫 번호 — 보관이 한 잠금으로 훑음(frontier); 스트림이 이미 그 구간 안이거나 파일 끝까지 다 있으면 없음)로 리더를 옮겨 두는 짧은 데몬
(native-vt-park-<t> — 캡처를 weakref로만, _track, 본문 전체를 막아 예외는 기록 + 트레이스백)을 띄움 — 재생이 보관 끝에 닿을 때 스트림(①)
으로 이어져 멎지 않게(ffmpeg 방식의 _store_frontier·park와 같은 생각). 언제 옮기나(끝 검토 I-3): 이어 읽기(목표 없는 read = 재생)의 적중은
곧바로(재생이 보관 끝에 닿기 전에 리더가 준비되어야 함), 명시 이동(set 뒤의 read — 끌기·←→)의 적중은 PREP_QUIET_S(미리 띄우기와 같은
값) 동안 다음 read가 없을 때만 — 그 전에 오는 어느 read든 그 예약을 취소(끄는 동안에는 리더를 다시 세우지 않음: 채우는 도중이나 흩어진
조각에 닿을 때마다 _seek_mutex를 쥔 재시작이 나지 않게). 리더는 _seek_mutex 아래에서만 세움(미리 띄우기와 같은 규칙): 그 잠금을 쥐는
시간은 옛 리더의 한 장 + 새 리더 시작이고, 그동안 보관의 read는 기다리지 않음(_seek_mutex 밖). 잡은 뒤 _lock으로 다시 봄 — 취소·닫힘·
보관 없음·set만 한 목표·옮길 자리가 이제 없음·스트림이 이미 t면 아무것도 안 함, 아니면 _restart_stream(K = 0, pos는 건드리지 않음 —
내주는 자리는 보관이 정함; 실패는 그 함수의 죽음 길). 같은 t가 예약·진행 중이면 다시 띄우지 않고, 보관이 아닌 길의 명시 이동(부품
꺼내기·리더 재시작)·stop_memory_cache(release·죽음)는 예약을 취소. 미리 띄우기와 뼈대(띄우기·스레드 본문)를 같은 도우미
(_start_background·_run_background)로 씀.
"""

import collections
import ctypes
import math
import os
import sys
import threading
import time
import traceback
import weakref
from fractions import Fraction

import cv2

from yesoncheck import (file_change, frame_cache_budget, h264_cache_rules, h264_gain, mac_fast_seek, mac_h264_cache, movie_pipe_source,
                        native_cache_filler, native_store_handover, ui_text)
from yesoncheck.mac_pyobjc import _IMPORT_LOCK, PYOBJC_NAMES, _prefetch_names, cf_values  # noqa: F401 — 잠금·이름 묶음은 mac_pyobjc 한 곳(옛 이름으로도 읽힘)
from yesoncheck.frame_handles import NativeHandle, wrap_native
from yesoncheck.mac_native_gate import NATIVE_MODE_ENV
from yesoncheck.movie_pipe_source import PLAY_LOG_PREFIX
from yesoncheck.native_frame_store import REGISTRY, NativeFrameStore

NATIVE_READAHEAD = 4  # 읽기 스레드가 미리 받아 두는 프레임 수 (4K BGRA 33.2MB/장 — 캡처당 총량은 모듈 설명)
NATIVE_KEEP_BEHIND = 8  # 링: 리더에서 최근 꺼낸 프레임 보관 수 = 뒤로 재시작이 미리 채우는 장수 (Ruling 8·11 ①)
NATIVE_H264_KEEP_BEHIND_MAX = 24  # H.264(long-GOP — 색이 걸린 창)의 링·뒤로 재시작 미리 채우기 장수 상한 (keep_behind_for — 과제 9, 2026-12-04)
NATIVE_H264_KEEP_BEHIND_BYTES = 512 * 2 ** 20  # 그 링이 붙드는 표면(BGRX)의 한도 512MiB — 1080p는 장수 상한 24장(199MB)이 먼저, 4K 16장(531MB)
NATIVE_SEEK_FORWARD_MAX = 24  # 앞으로 이만큼까지는 큐·리더에서 꺼내 버림 (그보다 멀면 재시작)
NATIVE_READ_TIMEOUT_S = 30.0  # read()·생성자가 빈 큐를 기다리는 한도: 넘으면 멈춘 리더(NAS hard mount 등)로 보고 실패 처리
NATIVE_LOG_PREFIX = f"{PLAY_LOG_PREFIX} 네이티브(VideoToolbox):"  # 열기 기록 줄·도중 실패 기록의 머리 — 기록에 이 줄이 있으면 네이티브 경로
NATIVE_FAILURE_HEADLINE = "VideoToolbox로 영상을 읽다가 도중에 실패해 이 영상을 더 읽을 수 없습니다"  # 도중 실패의 기록·오류 창 첫 줄
NATIVE_READER_THREAD = "native-vt-reader"  # 읽기 스레드 이름의 머리 (뒤에 리더 시작 번호)
NATIVE_PREP_THREAD = "native-vt-prep"  # 빠른 탐색 뒤 리더를 미리 띄우는 짧은 스레드 이름의 머리 (뒤에 띄울 번호)
NATIVE_PARK_THREAD = "native-vt-park"  # 보관에서 내주는 동안 리더를 보관 끝으로 옮겨 두는 짧은 스레드 이름의 머리 (Task 5 — 옮겨 두기)
NATIVE_DISPOSE_THREAD = "native-vt-dispose"  # 보관이 뺀 프레임을 놓는 짧은 스레드 이름의 머리 (뒤에 장수 — _dispose_frames)
DISPOSE_INLINE_MAX = 2  # 보관이 뺀 프레임이 이만큼까지면 스레드를 띄우지 않고 그 자리에서 놓음 (한 장 약 2ms — 스레드를 띄우는 것보다 쌈)
DISPOSE_TRACK_WAIT_S = 0.05  # 놓기 스레드를 등록부에 올릴 때 그 잠금을 기다리는 한도 — 넘으면 그 자리에서 놓음 (_dispose_frames: GC finalizer 길의 재진입)
STORE_READER_FRAMES = True  # 리더에서 꺼낸 프레임도 보관(창 안·몫 안이면)에 넣음 — _pull이 부를 때마다 읽음 (잠정 — 재생 fps 켬/끔 측정으로 정함)
NATIVE_READS = movie_pipe_source._ReadClock()  # 이 프로세스의 모든 네이티브 캡처의 read (빠른 탐색 부품의 꺼내기도 read 안이라 함께 셈) — 채움기의 쉬는 때
READER_STATUS = {0: "unknown", 1: "reading", 2: "completed", 3: "failed", 4: "cancelled"}  # AVAssetReaderStatus
_STACK_HEADER = "읽던 곳 (가장 최근 호출이 마지막):\n"
_BACKGROUND_LOCK = threading.Lock()
_BACKGROUND = weakref.WeakSet()  # 읽기·미리 띄우기 스레드 등록부 — 약한 참조라 끝나고 놓인 스레드는 저절로 빠짐 (join_background_threads)


def _track(thread, wait_s=None):
    """(스레드를 만드는 곳 — 시작 전) 등록부에 넣고 그대로 돌려줌. wait_s를 주면 등록부 잠금을 그만큼만 기다리고 못 잡으면 RuntimeError
    (넣지 않음) — 이 스레드가 이미 그 잠금을 쥔 채일 수 있는 곳(_dispose_frames: GC가 부른 finalizer 길)에서 끝없이 기다리지 않게."""
    if wait_s is None:
        with _BACKGROUND_LOCK:
            _BACKGROUND.add(thread)
        return thread
    if not _BACKGROUND_LOCK.acquire(timeout=wait_s):
        raise RuntimeError(f"뒤 스레드 등록부의 잠금을 {wait_s:g}초 안에 잡지 못했습니다")
    try:
        _BACKGROUND.add(thread)
    finally:
        _BACKGROUND_LOCK.release()
    return thread


def join_background_threads(timeout_s):
    """(앱이 끝날 때 — app.finish_native_threads) 등록부의 살아 있는 읽기·미리 띄우기 스레드가 끝나기를 모두 합쳐 timeout_s초까지 기다리고, 그래도
    살아 있는 스레드의 이름을 돌려줌(없으면 빈 목록). 기다리는 사이 새로 생긴 것(미리 띄우기가 띄운 리더의 읽기 스레드)도 다시 봄."""
    deadline = time.monotonic() + timeout_s
    while True:
        with _BACKGROUND_LOCK:
            alive = [thread for thread in _BACKGROUND if thread.is_alive()]
        remaining = deadline - time.monotonic()
        if not alive or remaining <= 0:
            return [thread.name for thread in alive]
        alive[0].join(remaining)


def native_escape_hint(codec="prores"):
    """오류 창 글의 끝 줄 — 탈출구 안내. 문장은 한글 그대로이고 메뉴 이름은 지금 화면의 글(글자 표 — 언어를 따름).
    네이티브를 끄는 메뉴는 없음(2026-12-08 — 재생 디코더 (Mac)에서 ffmpeg를 고르는 항목을 뺌) — 환경 변수만.
    codec "h264"(색이 걸린 창에서만 네이티브 — mac_native_gate ⑦′)는 끄면 파이프가 아니라 예전 방식(OpenCV)으로 가고 색 설정을 꺼도 그리 가므로
    그 메뉴 안내를 앞에 둠."""
    env = f"환경 변수 {NATIVE_MODE_ENV}=off (그 실행만)"
    if codec == "h264":
        return f"탈출구(네이티브 재생을 끄고 예전 방식(OpenCV)으로 엶): Settings → {ui_text.text('settings.qt_color')} 끄기 또는 {env}"
    return f"탈출구(네이티브 재생을 끄고 ffmpeg 파이프로 엶): {env}"

# 세션에서 꺼낸 결과 (take·peek)
_FRAME = "frame"  # 프레임 (값: NativeFrameArray)
_END = "end"  # 리더가 정상으로 끝남 (status completed) — 캡처가 받은 수로 EOF 불변식을 봄
_FAILED = "failed"  # 리더 실패·읽기 스레드 예외 (값: 사유 글)
_TIMEOUT = "timeout"  # 한도 동안 아무것도 오지 않음
_STOPPED = "stopped"  # 세션을 멈춤 (release·죽음·재시작)

_FRAMEWORKS = None  # _pyobjc()가 처음 부를 때 채움

VIDEOTOOLBOX_FRAMEWORK = "/System/Library/Frameworks/VideoToolbox.framework/VideoToolbox"  # VTIsHardwareDecodeSupported를 ctypes로 (Ruling 15)
_HW_PROBE_LOCK = threading.Lock()
_HW_PROBE = None  # ctypes로 묶은 VTIsHardwareDecodeSupported (_ctypes_hw_probe가 처음 부를 때)
_HW_PROBE_FAILURE = None  # 묶지 못한 사유 — 기록에 한 번 찍은 뒤 다시 열어 보지 않음
HW_LABELS = {True: "yes", False: "no", None: "?"}  # hardware_decode_supported → hw= 낱말 (열기 기록 줄·check_frozen_imports 결과 줄이 함께 씀)


class NativeCaptureError(Exception):
    """네이티브 캡처를 열지 못함 (생성자·open_native_capture만 올림 — 그 뒤의 실패는 캡처 안에서 끝남). reason: 원인, path: 파일."""

    def __init__(self, reason, path):
        super().__init__(f"{reason}: {path}")
        self.reason = reason
        self.path = path


class _Frameworks:
    """_pyobjc()가 불러온 PyObjC 모듈 묶음. VideoToolbox는 PyObjC 래퍼(pyobjc-framework-VideoToolbox)가 없으면 None (의존성을 더하지
    않음 — 빌드에는 넣지 않으므로 _hardware_decode_supported가 ctypes로 프레임워크를 직접 부름). 이 묶음(fw)을 인자로 받는 함수
    (_Movie·_valid_time·_start_reader·_wrap_sample·_reader_outcome·_hardware_decode_supported)는 _pyobjc()가 돌려준 것으로만 부를 것 — 네이티브
    묶음의 이름 미리 찾기(mac_pyobjc.PYOBJC_NAMES) 뒤라야 이름을 잠금 밖에서 처음 찾지 않음."""

    def __init__(self, objc, AVFoundation, CoreMedia, Foundation, Quartz, VideoToolbox):  # noqa: N803 (모듈 이름 그대로)
        self.objc = objc
        self.AVFoundation = AVFoundation
        self.CoreMedia = CoreMedia
        self.Foundation = Foundation
        self.Quartz = Quartz
        self.VideoToolbox = VideoToolbox


def _pyobjc():
    """PyObjC 모듈 묶음 — 처음 부를 때 잠금 아래에서 불러오고, 첫 리더보다 먼저 copyNextSampleBuffer의 소유 규칙(+1, Copy 규칙)을
    PyObjC에 알린다 (모듈 설명의 '샘플 버퍼 누수' — 한 번, 이 자리에서만). 같은 잠금 아래 이 모듈이 쓰는 이름을 미리 찾음(PYOBJC_NAMES["mac_native_source"]
    — 두 스레드의 첫 동시 찾기가 KeyError; 잠금·묶음은 mac_pyobjc, 다른 모듈의 묶음은 그 모듈이 mac_pyobjc.prefetch로). PyObjC가 없거나 이름이 없으면 그 예외 그대로 (생성자가 NativeCaptureError로 감쌈)."""
    global _FRAMEWORKS
    with _IMPORT_LOCK:
        if _FRAMEWORKS is None:
            import objc
            import AVFoundation
            import CoreMedia
            import Foundation
            import Quartz

            objc.registerMetaDataForSelector(
                b"AVAssetReaderOutput", b"copyNextSampleBuffer", {"retval": {"already_cfretained": True}})
            try:
                import VideoToolbox
            except ModuleNotFoundError as exc:
                if exc.name != "VideoToolbox":  # 래퍼는 있는데 그 안의 import가 깨짐 — 감추지 않음
                    raise
                VideoToolbox = None
            modules = {"AVFoundation": AVFoundation, "CoreMedia": CoreMedia, "Foundation": Foundation, "Quartz": Quartz,
                       "VideoToolbox": VideoToolbox}
            for module_name, names in PYOBJC_NAMES["mac_native_source"].items():
                if modules[module_name] is not None:  # VideoToolbox 래퍼가 없으면 건너뜀 (선택 모듈)
                    _prefetch_names(modules[module_name], names)
            _FRAMEWORKS = _Frameworks(objc, AVFoundation, CoreMedia, Foundation, Quartz, VideoToolbox)
        return _FRAMEWORKS


def frameworks():
    """_pyobjc()의 공개 이름 — 다른 모듈(mac_colorsync)이 같은 import 잠금으로 PyObjC를 얻는 길 (동작 그대로; 부를 때마다 _pyobjc를 찾아
    시험의 바꿔치기도 닿음)."""
    return _pyobjc()


class ColorSlot:
    """한 파일의 색 기준 칸 — 캡처(_Movie)가 연 때의 형식 설명을 쥐고, 처음 basis()를 부를 때 mac_colorsync.basis_from_format_description으로
    정해 잠금 아래 쥔다(열기는 정하지 않음 — 'QuickTime과 같은 색'을 끈 앱은 색 코드를 한 줄도 타지 않음). 그 캡처의 프레임 손잡이가 모두
    이 칸을 가리킨다(와이프는 면마다 자기 파일의 기준). 실패도 쥐고 부를 때마다 ColorConversionError(원인 사슬 그대로) — 다시 시도하지 않음.
    probe: 그 파일의 MovieProbe(없으면 None) — gain()이 H.264 RGB 배율을 걸 면인지 봄."""

    def __init__(self, format_description, probe=None):
        self._format_description = format_description
        self._probe = probe
        self._lock = threading.Lock()
        self._basis = None
        self._error = None

    def gain(self):
        """이 파일의 면에 곱할 RGB 배율 — 비디오 범위 8비트 H.264(h264_gain.gain_wanted)면 프로세스의 배율(mac_h264_gain.gain() — 처음이면
        그 자리에서 한 번 잼), 그 밖·probe 없음은 1.0(mac_h264_gain을 불러오지도 않음)."""
        if self._probe is None or not h264_gain.gain_wanted(self._probe):
            return 1.0
        from yesoncheck import mac_h264_gain  # 늦게 — 대상 면이 있을 때만

        return mac_h264_gain.gain()

    def basis(self):
        from yesoncheck import mac_color, mac_colorsync  # 늦게 — 끈 앱은 부르지 않음

        with self._lock:
            if self._basis is None and self._error is None:
                try:
                    self._basis = mac_colorsync.basis_from_format_description(self._format_description)
                except Exception as exc:  # 쥐고 아래에서 크게 올림
                    self._error = exc
                self._format_description = None  # 정했으면 더 쓰지 않음
            if self._error is not None:
                raise mac_color.ColorConversionError(
                    f"영상의 색 기준을 정하지 못했습니다 — {type(self._error).__name__}: {self._error}") from self._error
            return self._basis


def _frame_index(value, timescale, start, rate):
    """PTS(value/timescale초) → 프레임 번호 = round((PTS − 트랙 시작 start초) × r) — 전부 정확한 분수(Fraction)라 프레임마다 따로
    계산해도 오차가 쌓이지 않는다 (23.976fps·시간 단위 600에서 1만 장 시험). 반올림은 0.5에서 위로 (파일이 반올림해 둔 PTS는 ±0.5틱
    — 1프레임의 1/50 안팎이라 경계에 닿지 않음)."""
    return math.floor((Fraction(value, timescale) - start) * rate + Fraction(1, 2))


def _valid_time(CM, t):  # noqa: N803
    """유효하고 유한한 CMTime인가 (무한·불확정·잘못된 값은 아님)."""
    invalid = CM.kCMTimeFlags_PositiveInfinity | CM.kCMTimeFlags_NegativeInfinity | CM.kCMTimeFlags_Indefinite
    return bool(t.flags & CM.kCMTimeFlags_Valid) and not t.flags & invalid and t.timescale > 0


class _Movie:
    """AVURLAsset의 첫 영상 트랙과 번호·시각 계산 값. rate: probe의 r_frame_rate (정확한 분수 — 탐색 시각과 PTS → 번호 둘 다).
    probe: 연 파일의 MovieProbe — 색 칸(ColorSlot)이 H.264 RGB 배율을 걸지 봄."""

    def __init__(self, fw, path, rate, probe=None):
        AVF, CM = fw.AVFoundation, fw.CoreMedia  # noqa: N806
        if rate.numerator > 0x7FFFFFFF:  # 프레임 시각 index/r의 분모가 CMTime 시간 단위(int32)에 들어가야 함
            raise RuntimeError(f"프레임 속도 {rate}의 분자가 CMTime 시간 단위(32비트)를 넘습니다")
        self.rate = rate
        self._CM = CM
        with fw.objc.autorelease_pool():
            url = fw.Foundation.NSURL.fileURLWithPath_(path)
            # 옵션·설정 사전은 순수 CF 값으로(cf_values — 프레임워크가 쥐었다가 자기 스레드에서 읽음, mac_pyobjc 설명)
            options = cf_values(fw.Foundation, {AVF.AVURLAssetPreferPreciseDurationAndTimingKey: True})
            self.asset = AVF.AVURLAsset.URLAssetWithURL_options_(url, options)
            tracks = self.asset.tracksWithMediaType_(AVF.AVMediaTypeVideo)
            if tracks is None or len(tracks) == 0:
                raise RuntimeError("AVFoundation이 영상 트랙을 찾지 못했습니다 (깨진 파일이거나 AVFoundation이 못 읽는 형식)")
            self.track = tracks[0]
            size = self.track.naturalSize()
            self.width, self.height = int(size.width), int(size.height)
            start = self.track.timeRange().start
            segments = self.track.segments() or ()
            # 영상이 늦게 시작하는 파일(빈 첫 편집 — 예: 소리는 0초, 영상은 0.5초부터): timeRange는 빈 편집의 시작(0)이라 번호의 바탕이
            # 아님 — 0번 그림의 시각은 첫 비어 있지 않은 segment의 시작. 처음부터 여는 리더도 그 시각부터(_start_reader — 빈 편집
            # 자리에 리더가 PTS 0으로 한 장을 더 내줌). 첫 segment가 비어 있지 않은 파일은 예전 값 그대로.
            self.starts_late = len(segments) > 0 and bool(segments[0].isEmpty())
            if self.starts_late:
                filled = [segment for segment in segments if not segment.isEmpty()]
                if not filled:
                    raise RuntimeError("영상 트랙의 segment가 모두 비어 있습니다 (그림이 없는 트랙)")
                start = filled[0].timeMapping().target.start
            if not _valid_time(CM, start):
                raise RuntimeError(f"영상 트랙의 시작 시각이 유효하지 않습니다: {start}")
            self.start_time = start  # CMTime — 탐색 시각의 바탕 (0번 그림의 시각)
            self.start = Fraction(start.value, start.timescale)  # 초 — 번호 계산의 바탕
            descriptions = self.track.formatDescriptions()
            if not descriptions:
                raise RuntimeError("영상 트랙에 형식 설명(format description)이 없습니다")
            self.codec_type = int(CM.CMFormatDescriptionGetMediaSubType(descriptions[0]))  # 'ap4h'·'apch' … (FourCharCode)
            self.color = ColorSlot(descriptions[0], probe=probe)  # 색 기준 — 정하는 것은 처음 basis()를 부를 때 (ColorSlot)

    def index_of(self, pts):
        """샘플 PTS(CMTime) → 프레임 번호 (_frame_index). 유효하지 않은 PTS는 RuntimeError (읽기 스레드 실패 → 죽음)."""
        if not _valid_time(self._CM, pts):
            raise RuntimeError(f"샘플 PTS가 유효하지 않습니다: {pts}")
        return _frame_index(pts.value, pts.timescale, self.start, self.rate)

    def time_of(self, index):
        """index번 프레임의 시각 = 트랙 시작 + index / r (CMTime — index/r은 분모가 r의 분자인 정확한 분수)."""
        offset = Fraction(index) / self.rate
        return self._CM.CMTimeAdd(self.start_time, self._CM.CMTimeMake(offset.numerator, offset.denominator))


def _start_reader(fw, movie, start_index):
    """새 AVAssetReader + 트랙 출력(32BGRA, IOSurface, alwaysCopiesSampleData=False — 리더가 버퍼를 복사하지 않음) → (리더, 출력).
    start_index > 0이면(영상이 늦게 시작하는 파일은 0도) 그 프레임 시각부터 끝까지(timeRange). 만들지 못하면 RuntimeError (리더 상태·오류 글 그대로)."""
    AVF, CM, Q = fw.AVFoundation, fw.CoreMedia, fw.Quartz  # noqa: N806
    with fw.objc.autorelease_pool():
        reader, error = AVF.AVAssetReader.assetReaderWithAsset_error_(movie.asset, None)
        if reader is None:
            raise RuntimeError(f"AVAssetReader를 만들지 못했습니다: {error}")
        settings = cf_values(fw.Foundation, {Q.kCVPixelBufferPixelFormatTypeKey: Q.kCVPixelFormatType_32BGRA,
                                             Q.kCVPixelBufferIOSurfacePropertiesKey: {}})  # 순수 CF 값 (mac_pyobjc.cf_values)
        output = AVF.AVAssetReaderTrackOutput.assetReaderTrackOutputWithTrack_outputSettings_(movie.track, settings)
        output.setAlwaysCopiesSampleData_(False)
        if not reader.canAddOutput_(output):
            raise RuntimeError("AVAssetReader가 트랙 출력을 받지 않습니다")
        reader.addOutput_(output)
        if start_index > 0 or movie.starts_late:
            reader.setTimeRange_(CM.CMTimeRangeMake(movie.time_of(start_index), CM.kCMTimePositiveInfinity))
        if not reader.startReading():
            raise RuntimeError(f"AVAssetReader startReading 실패 ({start_index}번 프레임부터): {_reader_state(reader)}")
    return reader, output


def _reader_state(reader):
    """리더 상태 글 — status 이름과 오류(도메인·코드·설명 전문)."""
    status = reader.status()
    return f"status={READER_STATUS.get(status, status)} error={reader.error()}"


def _copy_next_sample(output):
    """다음 샘플 (리더가 끝나거나 멈췄으면 None). 소유 규칙은 _pyobjc()의 메타데이터가 맞춤 — 여기서 CFRelease를 더하지 말 것.
    읽기 스레드가 부르는 단 한 자리 (멈춤 시험이 이 이름을 바꿔치기함). PyObjC는 이 호출 동안 GIL을 놓는다."""
    return output.copyNextSampleBuffer()


class _LockedBuffer:
    """CVPixelBuffer 하나의 읽기 잠금 주인 — NativeHandle.keepalive. 이 객체가 사라지면(마지막 뷰·손잡이가 놓일 때, 참조 계수만으로)
    잠금을 풀고 버퍼 참조를 놓는다 → 버퍼가 VideoToolbox 풀로 돌아감. 배열·캡처는 쥐지 않는다 (순환 없음 — 모듈 설명).
    잠금 해제가 실패하면(CVReturn ≠ 0) 예외를 올림 — 소멸자라 'Exception ignored in …'과 트레이스백으로 stderr에 드러남(삼키지 않음)."""

    def __init__(self, buffer, unlock, flags):
        self._buffer = buffer
        self._unlock = unlock
        self._flags = flags

    def __del__(self):
        buffer, self._buffer = self._buffer, None
        status = self._unlock(buffer, self._flags)
        if status != 0:
            raise RuntimeError(f"CVPixelBufferUnlockBaseAddress 실패 (CVReturn {status})")


def _wrap_sample(fw, movie, sample):
    """(읽기 스레드) 샘플 → NativeFrameArray: 영상 버퍼를 꺼내 PTS → 번호를 정한 뒤 _wrap_pixel_buffer. 어긋나면 RuntimeError."""
    CM = fw.CoreMedia  # noqa: N806
    buffer = CM.CMSampleBufferGetImageBuffer(sample)
    if buffer is None:
        raise RuntimeError("CMSampleBufferGetImageBuffer가 None입니다 (영상 버퍼 없는 샘플)")
    return _wrap_pixel_buffer(fw, movie, buffer, lambda: movie.index_of(CM.CMSampleBufferGetPresentationTimeStamp(sample)))


def _wrap_pixel_buffer(fw, movie, buffer, index):
    """CVPixelBuffer → NativeFrameArray: IOSurface·32BGRA·크기 확인, 바탕 주소 읽기 잠금(주인 _LockedBuffer가 풂), (높이, bytesPerRow)
    읽기 전용 memoryview를 wrap_native로 (높이, 너비, 4) 뷰에 씌움 — 손잡이의 번호는 index(정수, 또는 확인 뒤에 부를 함수 — 샘플은 PTS에서),
    색 칸은 movie.color(리더 프레임과 같은 색 기준·H.264 배율). 픽셀은 건드리지 않는다. 어긋나면 RuntimeError. 리더(_wrap_sample)와 빠른 탐색
    부품(mac_seek_fetcher — AVPlayerItemVideoOutput의 버퍼)이 함께 씀."""
    Q = fw.Quartz  # noqa: N806
    surface = Q.CVPixelBufferGetIOSurface(buffer)
    if surface is None:
        raise RuntimeError("CVPixelBufferGetIOSurface가 None입니다 (IOSurface가 받치지 않은 버퍼)")
    pixel_format = Q.CVPixelBufferGetPixelFormatType(buffer)
    if pixel_format != Q.kCVPixelFormatType_32BGRA:
        raise RuntimeError(f"픽셀 형식이 32BGRA가 아닙니다: {pixel_format:#x}")
    width, height = Q.CVPixelBufferGetWidth(buffer), Q.CVPixelBufferGetHeight(buffer)
    if (width, height) != (movie.width, movie.height):
        raise RuntimeError(f"버퍼 크기 {width}×{height}가 트랙 {movie.width}×{movie.height}와 다릅니다")
    if callable(index):
        index = index()
    status = Q.CVPixelBufferLockBaseAddress(buffer, Q.kCVPixelBufferLock_ReadOnly)
    if status != 0:
        raise RuntimeError(f"CVPixelBufferLockBaseAddress 실패 (CVReturn {status})")
    owner = _LockedBuffer(buffer, Q.CVPixelBufferUnlockBaseAddress, Q.kCVPixelBufferLock_ReadOnly)  # 이제부터 잠금은 주인의 몫
    row = Q.CVPixelBufferGetBytesPerRow(buffer)
    # as_buffer는 바탕 주소 위의 memoryview(복사 없음, 버퍼를 쥐지 않음) — 수명은 wrap_native의 .base 사슬 → 손잡이 → 주인이 지킴
    memory = Q.CVPixelBufferGetBaseAddress(buffer).as_buffer(height * row).cast("B", (height, row)).toreadonly()
    handle = NativeHandle(iosurface=fw.objc.pyobjc_id(surface), width=width, height=height, index=index, keepalive=owner,
                          color=movie.color)
    return wrap_native(memory, handle)


def _reader_outcome(fw, reader):
    """(읽기 스레드) copyNextSampleBuffer가 None을 준 뒤: 정상 끝(status completed)이면 (_END, None), 아니면 (_FAILED, 상태 글)."""
    if reader.status() == fw.AVFoundation.AVAssetReaderStatusCompleted:
        return _END, None
    return _FAILED, f"AVAssetReader가 정상 끝이 아닙니다: {_reader_state(reader)}"


class _ReaderSession:
    """AVAssetReader 하나 + 읽기 스레드(데몬) + 선읽기 큐(최대 NATIVE_READAHEAD장, Condition). start번 프레임부터 끝까지 차례로.
    읽기 스레드는 copyNextSampleBuffer → _wrap_sample → 큐에 넣기만 한다(번호 검사·EOF 불변식은 캡처가 꺼낼 때). 캡처를 붙잡지 않는다.

    리더(AVAssetReader·출력)는 만든 뒤 읽기 스레드만 만진다 — 다른 스레드가 cancelReading하면 그때 copyNextSampleBuffer 안에 있던 읽기
    스레드가 AVFoundation 안에서 죽는다(이 Mac 실측: 재시작 연타에서 SIGSEGV, faulthandler로 copyNextSampleBuffer 안). 그래서 stop()은
    정지 표지만 세우고, 읽기 스레드가 지금 하던 한 장을 마친 뒤(큐 자리를 기다리던 중이면 곧바로) 스스로 cancelReading하고 리더 참조를
    놓고 끝난다 — closed가 그때 선다. 세션은 리더 참조를 따로 두지 않는다(스레드 인자뿐 — 스레드가 끝나면 놓임)."""

    def __init__(self, fw, movie, start):
        self.start = start
        self.cond = threading.Condition()
        self.frames = collections.deque()  # 선읽기 큐 (읽기 스레드가 넣고 캡처가 꺼냄)
        self.stopped = False
        self.finished = None  # 읽기 스레드가 끝난 까닭: (_END, None) / (_FAILED, 사유 글) — 큐를 다 꺼낸 뒤에 드러남
        self.closed = threading.Event()  # 읽기 스레드가 (멈췄으면 cancelReading까지 하고) 리더 참조를 다 놓고 끝남
        reader, output = _start_reader(fw, movie, start)
        # 리더는 이 칸으로 넘기고 읽기 스레드가 꺼내 감 — 스레드 인자로 넘기면 threading.Thread가 _run이 끝난 뒤(closed 뒤)까지 쥔다
        self._handoff = (reader, output)
        thread = _track(threading.Thread(target=self._run, args=(fw, movie), name=f"{NATIVE_READER_THREAD}-{start}", daemon=True))
        try:
            thread.start()
        except BaseException:
            self._handoff = None
            reader.cancelReading()  # 스레드를 못 띄움 — 시작한 리더는 여기서 멈춤 (아직 아무도 읽지 않음)
            raise

    def _run(self, fw, movie):
        """(읽기 스레드) 큐에 자리가 나면 한 장씩. 정지 표지를 보면 리더를 cancelReading하고 끝남 — 리더를 만지는 단 하나의 스레드."""
        reader, output = self._handoff
        self._handoff = None
        try:
            self._read_loop(fw, movie, reader, output)
        except BaseException as exc:  # 캡처가 큐를 다 꺼낸 뒤 사유로 드러냄 (트레이스백 그대로 — 삼키지 않음)
            text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
            with self.cond:
                self.finished = (_FAILED, f"읽기 스레드에서 예외가 났습니다:\n{text.rstrip()}")
                self.cond.notify_all()
        finally:
            try:
                if reader.status() == fw.AVFoundation.AVAssetReaderStatusReading:  # 멈춤·예외로 중간에 나감 (끝·실패한 리더는 그대로)
                    reader.cancelReading()
            finally:
                del reader, output
                self.closed.set()

    def _read_loop(self, fw, movie, reader, output):
        while True:
            with self.cond:
                while len(self.frames) >= NATIVE_READAHEAD and not self.stopped:
                    self.cond.wait()
                if self.stopped:
                    return
            with fw.objc.autorelease_pool():  # 이 스레드에는 Cocoa 런루프의 풀이 없음
                sample = _copy_next_sample(output)
                frame = None if sample is None else _wrap_sample(fw, movie, sample)
                del sample  # 샘플을 다음 반복까지 끌지 않음 (버퍼는 frame의 주인이 쥠)
            if frame is None:
                if self.stopped:
                    return
                outcome = _reader_outcome(fw, reader)
                with self.cond:
                    self.finished = outcome
                    self.cond.notify_all()
                return
            with self.cond:
                if self.stopped:
                    return
                self.frames.append(frame)
                self.cond.notify_all()
            del frame  # 큐 자리를 기다리는 동안 한 장을 더 쥐지 않음

    def take(self, timeout, remove=True):
        """다음 결과 — (_FRAME, 프레임) · 큐가 비었고 읽기 스레드가 끝났으면 그 까닭 (_END·_FAILED) · (_STOPPED, None) · 한도 동안 아무것도
        없으면 (_TIMEOUT, None). remove=False면 프레임을 큐에 둔 채 봄 (생성자의 첫 프레임)."""
        deadline = time.monotonic() + timeout
        with self.cond:
            while not self.frames and self.finished is None and not self.stopped:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return _TIMEOUT, None
                self.cond.wait(remaining)
            if self.stopped:
                return _STOPPED, None
            if self.frames:
                if not remove:
                    return _FRAME, self.frames[0]
                frame = self.frames.popleft()
                self.cond.notify_all()
                return _FRAME, frame
            return self.finished

    def stop(self):
        """멈춤 (여러 번 불러도 됨, 기다리지 않음): 정지 표지 → 큐 비움(잠긴 버퍼를 놓음) → 읽기 스레드를 깨움. cancelReading과 리더 참조
        놓기는 읽기 스레드가 지금 하던 한 장을 마친 뒤 스스로 한다(클래스 설명) — 끝났는지는 closed."""
        with self.cond:
            if self.stopped:
                return
            self.stopped = True
            self.frames.clear()
            self.cond.notify_all()


def _ctypes_hw_probe():
    """VideoToolbox.framework의 VTIsHardwareDecodeSupported를 ctypes로 묶은 함수 (C 서명 Boolean(CMVideoCodecType) → c_bool(c_uint32);
    처음 부를 때 잠금 아래 한 번 묶고 다시 씀). 프레임워크를 열지 못하거나(OSError) 함수가 없으면(AttributeError) None — 그 사유를 기록에
    한 줄로 한 번만 찍고 다시 열어 보지 않음(조용한 hw=? 금지, 열 때마다 같은 줄이 쌓이지 않게). 그 밖의 예외는 그대로 올림.
    macOS(네이티브 캡처를 연 뒤 — 생성자가 PyObjC를 먼저 부름)에서만 불린다."""
    global _HW_PROBE, _HW_PROBE_FAILURE
    with _HW_PROBE_LOCK:
        if _HW_PROBE is None and _HW_PROBE_FAILURE is None:
            try:
                function = ctypes.CDLL(VIDEOTOOLBOX_FRAMEWORK).VTIsHardwareDecodeSupported
            except (OSError, AttributeError) as exc:
                _HW_PROBE_FAILURE = f"{type(exc).__name__}: {exc}"
                print(f"{NATIVE_LOG_PREFIX} 하드웨어 디코드 여부를 알 수 없음(hw=?) — {VIDEOTOOLBOX_FRAMEWORK}의 "
                      f"VTIsHardwareDecodeSupported를 열지 못했습니다: {_HW_PROBE_FAILURE}", flush=True)
            else:
                function.restype = ctypes.c_bool
                function.argtypes = [ctypes.c_uint32]
                _HW_PROBE = function
        return _HW_PROBE


def _hardware_decode_supported(fw, codec_type):
    """VTIsHardwareDecodeSupported(코덱 FourCharCode 정수 — 'ap4h'·'apch' …) → bool (기록 hw=yes|no). PyObjC VideoToolbox 래퍼가 있으면
    그것을, 없으면(빌드에는 넣지 않음 — Ruling 15) ctypes로 프레임워크를 직접(_ctypes_hw_probe). 프레임워크를 열지 못하면 None (기록 hw=?
    — 사유는 _ctypes_hw_probe가 한 번 찍음)."""
    if fw.VideoToolbox is not None:
        return bool(fw.VideoToolbox.VTIsHardwareDecodeSupported(codec_type))
    function = _ctypes_hw_probe()
    if function is None:
        return None
    return bool(function(codec_type))


def keep_behind_for(codec, width, height):
    """링 깊이 = 뒤로 재시작이 미리 채우는 장수(K). ProRes(그리고 코덱을 모르면)는 NATIVE_KEEP_BEHIND(8) — all-intra라 재시작이 싸서(≈24ms)
    그대로. H.264는 long-GOP라 재시작이 키프레임부터 디코드(이 Mac 1080p GOP 48·250에서 칸당 0.22~0.30초 — 슬라이더를 뒤로 끌 때 칸마다)
    → 표면 바이트 한도 NATIVE_H264_KEEP_BEHIND_BYTES 안에서 최대 NATIVE_H264_KEEP_BEHIND_MAX장(1080p 24장 — 11장 간격으로 뒤로 끌면 세 칸에
    한 번 재시작; 4K 16장 — 두 칸에 한 번), NATIVE_KEEP_BEHIND 아래로는 내리지 않음. 24장인 까닭: 이 Mac 1080p에서 링 24·32·48·64장의 뒤로
    끌기(11장 간격 43칸, 창 없이)는 중앙이 모두 0ms이고 합은 4.9·5.8·4.2·4.0초로 비슷한데 최악(재시작 한 번)은 501·572·622·655ms로 늘어남."""
    if codec != "h264":
        return NATIVE_KEEP_BEHIND
    by_bytes = NATIVE_H264_KEEP_BEHIND_BYTES // (width * height * 4)
    return max(NATIVE_KEEP_BEHIND, min(NATIVE_H264_KEEP_BEHIND_MAX, by_bytes))


class NativeVTCapture:
    """VideoToolbox(AVAssetReader) 32BGRA IOSurface 캡처 — cv2.VideoCapture 계약 (모듈 설명: 계약·번호·탐색·실패·스레드). probe:
    movie_pipe_source.MovieProbe (프레임 수·fps·크기를 파이프·cv2와 같은 출처로).

    생성자가 리더를 띄우고 첫 프레임이 올 때까지 기다린다(eager) — 못 열면 NativeCaptureError. 첫 프레임은 큐에 남아 첫 read()가 씀.
    keep_behind: 링 깊이 = 뒤로 재시작이 미리 채우는 장수(keep_behind_for — ProRes 8, H.264 1080p 24).
    시험용: restart_count(열기 뒤 리더를 새로 띄운 횟수 — 탐색 ④), is_dead(도중 실패로 죽음 — release는 아님),
    hardware_decode_supported(이 코덱의 하드웨어 디코드 여부, 알 수 없으면 None)."""

    def __init__(self, path, probe):
        if probe.width < 1 or probe.height < 1 or (probe.nb_frames or 0) < 1 or probe.avg is None or probe.r is None:
            raise NativeCaptureError(f"네이티브로 열 수 없는 probe입니다 (크기·프레임 수·프레임 속도가 있어야 함): {probe}", path)
        self._path = path
        self.codec = probe.codec  # probe의 코덱 글 ("prores"·"h264" — 색이 걸린 창의 H.264, mac_native_gate ⑦′)
        # 연 때의 파일 모습 — 도중 실패 때 '연 뒤에 다시 쓰였는지(다시 렌더링)' 견줌 (_die). 애셋을 만들기 전에 적음
        self._opened, self._stamp_problem = file_change.stamp_at_open(path)
        self._count = probe.nb_frames
        self._fps = float(probe.avg)
        self._width = probe.width
        self._height = probe.height
        self.keep_behind = keep_behind_for(probe.codec, probe.width, probe.height)
        self._lock = threading.Lock()
        self._session = None  # 지금 세션. None = 닫힘(release)·죽음
        self._pos = 0  # 다음에 내줄 프레임 번호
        self._stream_pos = 0  # 스트림 위치: 리더가 다음에 줄 번호 (재시작에서 시작 번호, 꺼낼 때마다 +1)
        self._ring = collections.OrderedDict()  # 번호 → 프레임: 리더에서 최근 꺼낸 keep_behind장 (연속 구간, 재시작에서 비움)
        self._target = None  # set()이 기록한 탐색 목표 (다음 read()가 실행)
        self._probe = probe
        # 빠른 탐색 (모듈 설명의 '빠른 탐색') — _fetcher·_fast_seek·_after_fetch·_closing·_prep_cancel은 _lock이 지킴
        self._seek_mutex = threading.Lock()  # read 전체와 미리 띄우기가 함께 잡음 (리더 재시작·부품 꺼내기가 겹치지 않게)
        self._fetcher = None  # 빠른 탐색 부품 (SeekFetcher) — 없음·멈춤·실패면 None
        self._fetcher_thread = None  # 부품을 만든 스레드(GUI) — 부품은 이 스레드에서만 닫음
        self._closing = []  # 떼어 놓았지만 아직 닫지 않은 부품 (다른 스레드가 멈춤 — 만든 스레드의 다음 호출이 닫음)
        self._fast_seek = "off"  # 부품이 없을 때의 상태: "off" | "failed"
        self._after_fetch = False  # 바로 앞의 이동이 부품이었고 스트림을 아직 다시 맞추지 않음 (이어 읽기 → 리더를 K = 0으로)
        self._prep_cancel = None  # 예약한 미리 띄우기의 취소 표지 (threading.Event)
        self._failed_noted = False  # start_fast_seek가 '앞서 실패한 파일이라 다시 쓰지 않음'을 이 캡처에서 기록했는가 (캡처마다 한 번)
        self._policy = "reader"  # 부품 정책 ("fetch"·"mixed"·"reader") — route에 넘김; start_fast_seek가 그때의 표(policy_for(codec))로 정함
        self._set_from = None  # 마지막 set 바로 앞의 위치(get(POS_FRAMES) 값) — 그 read의 '마지막으로 보인 번호' = 이것 − 1 (섞기 정책)
        self._forward_run = 0  # 연달아 마지막으로 보인 번호보다 앞으로 간 명시 목표 수 (섞기 정책 — route의 forward_run)
        self._fetch_ms = None  # '앞으로'(마지막으로 보인 번호보다 큰 n) 부품 이동에 걸린 ms의 이동 평균 (섞기 — mac_fast_seek.ema·reader_choice)
        self._restart_ms = None  # 리더 K = 0 재시작(앞으로·reader_k0 — 미리 채우기 없는 것; 첫 장까지)에 걸린 ms의 이동 평균
        self._fwd_reader = None  # 섞기의 앞으로를 리더로 고름 (reader_choice — True·False·None)
        self.fetch_count = 0  # 부품에서 꺼낸 수 (같은 n을 다시 준 것은 세지 않음)
        # 4K H.264 보관 (모듈 설명의 '탐색' ⓪·'메모리') — _store·_store_finalizer는 _lock이 지킴
        self._store = None  # NativeFrameStore — start_memory_cache가 만들고 stop_memory_cache(release·죽음)·GC가 닫음
        self._store_finalizer = None  # release 없이 버려진 캡처의 보관을 닫는 GC 길 (weakref.finalize(self, _close_memory_cache, 채움기, 보관))
        self._filler = None  # 그 보관의 채움기 (native_cache_filler.CacheFiller) — 보관과 함께 만들고 함께 멈춤
        self._store_reason_noted = False  # '쓰지 않음 — 사유' 줄을 이 캡처에서 찍었는가 (캡처마다 한 번)
        self._park_cancel = None  # 예약·진행 중인 옮겨 두기의 취소 표지 (threading.Event) — _lock이 지킴
        self._park_target = None  # 그 옮겨 두기가 리더를 세울 번호 (같은 t를 두 번 띄우지 않게)
        self._park_quiet = False  # 그 옮겨 두기가 조용한 시간(PREP_QUIET_S)을 기다리는 예약인가 — 다음 read가 취소 (명시 이동의 보관 적중)
        self.frame_bytes = 0  # 한 장의 표면 바이트(행 패딩 포함) — 첫 프레임에서 정함
        self.restart_count = 0
        self.is_dead = False
        # 여는 동안(애셋 열기 ~ 첫 프레임 기다림)도 프로세스 시계에는 '읽는 중' — 채우는 도중 ↑↓로 넘길 때 옛 파일의 채움기
        # (쉬는 때 = 이 시계)가 새 파일의 열기·첫 디코드와 다투지 않게 (끝 검토 I-5). 실패해도 내림.
        NATIVE_READS.enter()
        try:
            self._open_reader(path, probe)
        finally:
            NATIVE_READS.leave()

    def _open_reader(self, path, probe):
        """(생성자) 애셋을 열고 리더를 띄워 첫 프레임을 기다림 — 못 열면 NativeCaptureError (클래스 설명)."""
        try:
            fw = _pyobjc()
            movie = _Movie(fw, path, probe.r, probe=probe)
        except Exception as exc:  # PyObjC 없음·AVFoundation이 못 읽음 — 원인 사슬을 이어 올림
            raise NativeCaptureError(f"AVFoundation으로 영상을 열지 못했습니다 — {type(exc).__name__}: {exc}", path) from exc
        if (movie.width, movie.height) != (probe.width, probe.height):
            raise NativeCaptureError(f"AVFoundation의 크기 {movie.width}×{movie.height}가 ffprobe의 {probe.width}×{probe.height}와 "
                                     "다릅니다", path)
        self._fw = fw
        self._movie = movie
        self.hardware_decode_supported = _hardware_decode_supported(fw, movie.codec_type)
        try:
            session = _ReaderSession(fw, movie, 0)
        except Exception as exc:
            raise NativeCaptureError(f"AVAssetReader로 읽기를 시작하지 못했습니다 — {type(exc).__name__}: {exc}", path) from exc
        self._finalizer = weakref.finalize(self, session.stop)  # 세션을 멈추는 단 하나의 길 (release·죽음·GC·재시작이 같이 씀)
        timeout = NATIVE_READ_TIMEOUT_S
        outcome, value = session.take(timeout, remove=False)
        if outcome != _FRAME or value.native.index != 0:
            self._finalizer()
            if outcome == _FRAME:
                reason = f"첫 프레임의 번호가 0이 아니라 {value.native.index}입니다 (트랙 시작·PTS가 어긋남)"
            elif outcome == _END:
                reason = "리더가 프레임을 하나도 주지 않고 끝났습니다"
            elif outcome == _FAILED:
                reason = value
            else:
                reason = f"리더가 {timeout:g}초 안에 첫 프레임을 주지 않았습니다"
            raise NativeCaptureError(f"VideoToolbox로 첫 프레임을 받지 못했습니다 — {reason}", path)
        self.frame_bytes = value.strides[0] * value.shape[0]  # bytesPerRow × 높이 — 행 패딩까지 (보관의 몫 셈)
        self._session = session

    def color_basis(self):
        """이 파일의 색 기준 (mac_color.ColorBasis) — 처음 부를 때 정함, 못 정하면 ColorConversionError (ColorSlot)."""
        return self._movie.color.basis()

    def new_seek_fetcher(self):
        """이 파일의 빠른 탐색 부품(mac_seek_fetcher.SeekFetcher — 아직 pending) — 캡처의 애셋·_Movie(번호·탐색 시각의 바탕)와 같은 손잡이
        (_wrap_pixel_buffer — 색 칸 movie.color)로 만듦. 준비에는 메인 런 루프가 돌아야 함. 부른 쪽이 close할 것 — start_fast_seek의
        기본 부품(그때는 캡처가 닫음)."""
        from yesoncheck.mac_seek_fetcher import AVPlayerBackend, SeekFetcher  # 늦게 — 부품을 만들 때만

        fw, movie = self._fw, self._movie
        return SeekFetcher(AVPlayerBackend(fw, movie, lambda buffer, index: _wrap_pixel_buffer(fw, movie, buffer, index)),
                           fetch_timeout=mac_fast_seek.FETCH_TIMEOUT_S.get(self._policy))

    # ------------------------------------------------------------ 빠른 탐색 (모듈 설명의 '빠른 탐색')

    def start_fast_seek(self, make_fetcher=None):
        """(GUI 스레드) 빠른 탐색 부품을 만듦 — 닫힘·죽음·이미 있음·그 파일이 이 프로세스에서 실패함이면 아무것도 안 함, 정책이 reader인
        코덱(표에 없는 코덱)·부품을 쓰지 않을 사유가 있는 파일은 기록 한 줄만 (fetch·mixed는 부품을 만듦). make_fetcher: 부품을 만드는 함수(기본 new_seek_fetcher). 만들다
        예외면 실패(_fast_seek_failed — 기록·창 한 번). 만든 부품은 아직 준비 전(pending) — 준비되기 전의 read는 지금 길 그대로."""
        name = os.path.basename(self._path)
        with self._lock:
            if self._session is None or self._fetcher is not None:
                return
        if mac_fast_seek.has_failed(self._path):
            if not self._failed_noted:  # 메뉴를 껐다 켜도 다시 시도하지 않는다는 것을 기록에 (캡처마다 한 번)
                self._failed_noted = True
                print(f"{mac_fast_seek.LOG_PREFIX} 이 파일은 앞서 빠른 탐색에 실패해 이 창에서는 다시 쓰지 않음: {name}", flush=True)
            return
        self._policy = mac_fast_seek.policy_for(self.codec)  # 부품 없이 read는 어느 정책이든 지금 규칙 (route — fetcher_ready 거짓)
        with self._lock:
            self._fetch_ms, self._restart_ms, self._fwd_reader = mac_fast_seek.recall_costs(self._path)
        if self._policy not in ("fetch", "mixed"):
            print(f"{mac_fast_seek.LOG_PREFIX} 빠른 탐색 부품을 쓰지 않음 — {self.codec}는 정책이 {self._policy}: {name}", flush=True)
            return
        reason = mac_fast_seek.fast_seek_ineligible_reason(self._probe)
        if reason is not None:
            print(f"{mac_fast_seek.LOG_PREFIX} 빠른 탐색 부품을 쓰지 않음 — {reason}: {name}", flush=True)
            return
        began = time.perf_counter()
        try:
            fetcher = (make_fetcher or self.new_seek_fetcher)()
        except Exception as exc:
            self._fast_seek_failed(f"부품을 만들지 못했습니다 — {type(exc).__name__}: {exc}", traceback.format_exc())
            return
        with self._lock:
            self._fetcher_thread = threading.get_ident()
            if self._session is None:  # 만드는 사이 다른 스레드가 닫음
                self._closing.append(fetcher)
            else:
                self._fetcher = fetcher
        self._close_stashed_fetchers()
        print(f"{mac_fast_seek.LOG_PREFIX} 빠른 탐색 부품을 만듦: {name} ({(time.perf_counter() - began) * 1000:.1f}ms)", flush=True)

    def stop_fast_seek(self):
        """부품을 떼고 미리 띄우기를 취소 (여러 번 불러도 됨, 어느 스레드에서도). 위치·스트림은 그대로. 부품은 만든 스레드에서만 닫음 — 다른
        스레드(읽기·미리 띄우기 스레드의 죽음, 다른 스레드의 release)면 떼어 놓기만 하고 만든 스레드의 다음 호출(read·get·set·release·
        stop_fast_seek·fast_seek_state)이 닫음; 뗀 뒤로는 부품을 쓰지 않음."""
        with self._lock:
            self._detach_fetcher_locked()
            if self._fast_seek != "failed":
                self._fast_seek = "off"
        self._close_stashed_fetchers()

    def fast_seek_ready(self):
        return self.fast_seek_state() == "ready"

    def fast_seek_state(self):
        """"off" | "pending" | "ready" | "failed" — 부품이 있으면 그 상태를 물음(기다리지 않음). 부품이 실패로 넘어갔으면(준비 한도 등) 여기서
        실패 처리(_fast_seek_failed)."""
        self._close_stashed_fetchers()
        with self._lock:
            fetcher, state = self._fetcher, self._fast_seek
        if fetcher is None:
            return state
        try:
            state = fetcher.state()
        except Exception as exc:
            self._fast_seek_failed(f"부품의 상태를 보다 예외가 났습니다 — {type(exc).__name__}: {exc}", traceback.format_exc())
            return "failed"
        if state in ("pending", "ready"):
            return state
        reason = fetcher.reason if state == "failed" else f"부품이 뜻밖의 상태입니다: {state}"
        self._fast_seek_failed(reason, "")
        return "failed"

    def _detach_fetcher_locked(self):
        """(_lock 안) 부품을 떼어 닫을 목록에 넣고 미리 띄우기를 취소."""
        fetcher, self._fetcher = self._fetcher, None
        if fetcher is not None:
            self._closing.append(fetcher)
        self._after_fetch = False
        cancel, self._prep_cancel = self._prep_cancel, None
        if cancel is not None:
            cancel.set()

    def _close_stashed_fetchers(self):
        """떼어 놓은 부품을 닫음 — 부품을 만든 스레드에서만 (AVPlayer는 만든 스레드에서). 닫다 실패하면 기록 + 트레이스백 (예외를 내지 않음 —
        read·release 안)."""
        if self._fetcher_thread != threading.get_ident():
            return
        with self._lock:
            closing, self._closing = self._closing, []
        for fetcher in closing:
            try:
                fetcher.close()
            except Exception:
                try:
                    print(f"{mac_fast_seek.LOG_PREFIX} 빠른 탐색 부품을 닫지 못했습니다: {self._path}\n{traceback.format_exc().rstrip()}",
                          file=sys.stderr, flush=True)
                except Exception:
                    _last_resort(f"빠른 탐색 부품을 닫지 못했습니다: {self._path}")

    def _fast_seek_failed(self, reason, details):
        """빠른 탐색 실패: 부품을 떼어 닫고 상태 failed, 그 파일은 이 프로세스에서 다시 쓰지 않음(mac_fast_seek.mark_failed), 기록(stderr)에
        사유 전문 + 트레이스백, 오류 창은 그 경로가 처음일 때만(Qt 루프 — 전달자). 예외를 내지 않음 (read 안)."""
        try:
            with self._lock:
                self._detach_fetcher_locked()
                self._fast_seek = "failed"
            self._close_stashed_fetchers()
            first = not mac_fast_seek.has_failed(self._path)
            mac_fast_seek.mark_failed(self._path)
            details = details.rstrip()
            print(f"{mac_fast_seek.LOG_PREFIX} {mac_fast_seek.FAILURE_HEADLINE}: {self._path}\n원인: {reason}"
                  + (f"\n\n{details}" if details else ""), file=sys.stderr, flush=True)
            if not first:
                return
            from PyQt5.QtCore import QCoreApplication

            if QCoreApplication.instance() is not None:
                from yesoncheck import error_window, movie_pipe_source, ui_text

                context = f"{mac_fast_seek.FAILURE_HEADLINE}.\n파일: {self._path}\n원인: {reason}"
                text = error_window.with_details(context, details) if details else context
                movie_pipe_source._window_relay().requested.emit(f"{text}\n\n{ui_text.text(mac_fast_seek.ESCAPE_HINT_KEY)}")
        except Exception:
            _last_resort(f"{mac_fast_seek.FAILURE_HEADLINE}: {self._path}\n원인: {reason}")

    def _note_cost(self, restart_ms=None, fetch_ms=None):
        """(섞기의 앞으로 고르기) 걸린 시간을 이동 평균에 넣고 고른 것을 다시 정해 이 프로세스에 기억 (mac_fast_seek.reader_choice·remember_costs)."""
        with self._lock:
            if restart_ms is not None:
                self._restart_ms = mac_fast_seek.ema(self._restart_ms, restart_ms)
            if fetch_ms is not None:
                self._fetch_ms = mac_fast_seek.ema(self._fetch_ms, fetch_ms)
            self._fwd_reader = mac_fast_seek.reader_choice(self._fwd_reader, self._restart_ms, self._fetch_ms)
            costs = (self._fetch_ms, self._restart_ms, self._fwd_reader)
        mac_fast_seek.remember_costs(self._path, costs)

    def _schedule_prep(self, n):
        """(read 안) 미리 띄우기 예약: 앞 예약을 취소하고, PREP_QUIET_S 동안 새 부품 이동이 없으면 리더를 n에 띄우는 짧은 데몬 스레드
        (캡처를 weakref로만 쥠). 스레드를 띄우지 못하면(RuntimeError: can't start new thread 등) read 밖으로 내지 않고 기록 + 트레이스백,
        예약을 지움(시작 못 한 표지가 남지 않게) — 미리 띄우기 없이 계속(다음 이어 읽기는 지금 길의 재시작)."""
        cancel = threading.Event()
        with self._lock:
            if self._session is None or self._fetcher is None:
                return
            old, self._prep_cancel = self._prep_cancel, cancel
        if old is not None:
            old.set()
        _start_background(self, _prep_main, "_prep_cancel", n, cancel, NATIVE_PREP_THREAD,
                          f"{mac_fast_seek.LOG_PREFIX} 리더를 {n}번에 미리 띄울 스레드를 시작하지 못했습니다(미리 띄우기 없이 계속)")

    def _prep(self, n, cancel):
        """(미리 띄우기 스레드) _seek_mutex 아래에서 아직 n에 서 있고(취소 안 됨·pos == n·set만 한 목표 없음) n이 끝 자리가 아니고 스트림이
        n이 아니면 리더를 n에서 K = 0으로 —
        read와 겹치지 않음(재시작이 두 번 나지 않음, 부품이 꺼내는 중이 아님). 재시작 실패는 _restart_stream의 죽음 길 그대로."""
        with self._seek_mutex:
            with self._lock:
                session = self._session
                if (cancel.is_set() or session is None or self._pos != n or self._stream_pos == n or n >= self._count
                        or self._target is not None):  # 끝 자리는 띄울 장이 없음, set만 한 목표가 있으면 옛 자리는 쓸모없음
                    return
                if self._prep_cancel is cancel:
                    self._prep_cancel = None
            # 시간은 재지 않음(앞으로 고르기를 흐리지 않게) — 잠금 안에서는 옛 리더가 하던 한 장을 마치기를 기다리고(막 띄운 리더면 첫 장 디코드만큼)
            # 새 리더를 시작만 함; 새 리더의 첫 장 디코드는 읽기 스레드에서, 그 첫 장을 기다리는 일은 다음 스트림·버리기 read가 함
            self._restart_stream(session, n, n)

    def _cancel_park_locked(self):
        """(_lock 안) 예약·진행 중인 옮겨 두기를 취소 (진행 중이면 이미 세우는 리더는 그대로 — 그 뒤로 다시 보지 않음)."""
        cancel, self._park_cancel, self._park_target = self._park_cancel, None, None
        if cancel is not None:
            cancel.set()

    def _schedule_park(self, t, quiet=False):
        """(read 안, _lock 밖) 옮겨 두기 예약 (모듈 설명의 '옮겨 두기'): 같은 t가 이미 예약·진행 중이면 아무것도 안 함, 앞 예약은 취소하고
        리더를 t로 옮기는 짧은 데몬 스레드를 띄움(캡처를 weakref로만) — quiet가 거짓(이어 읽기의 보관 적중 = 재생)이면 곧바로 옮기고,
        참(명시 이동의 보관 적중 = 끄는 중)이면 PREP_QUIET_S 동안 다음 읽기가 없을 때만(그 전의 다음 read가 취소 — _read_from_store).
        스레드를 띄우지 못하면 read 밖으로 내지 않고 기록 + 트레이스백, 예약을 지움 — 옮겨 두기 없이 계속(보관 끝에서는 지금 길의 재시작)."""
        cancel = threading.Event()
        with self._lock:
            if self._session is None or self._store is None:
                return
            if self._park_cancel is not None and self._park_target == t:
                return
            old, self._park_cancel, self._park_target = self._park_cancel, cancel, t
            self._park_quiet = quiet
        if old is not None:
            old.set()
        _start_background(self, _park_quiet_main if quiet else _park_main, "_park_cancel", t, cancel, NATIVE_PARK_THREAD,
                          f"{mac_h264_cache.LOG_PREFIX} 리더를 보관 끝({t}번)으로 옮겨 둘 스레드를 시작하지 못했습니다(옮겨 두기 없이 계속)")

    def _park(self, t, cancel):
        """(옮겨 두기 스레드) _seek_mutex 아래에서 _lock으로 다시 봄 — 취소·세션 없음·보관 없음·set만 한 목표·옮길 자리가 이제 없음
        (park_at — 보관 끝은 한 잠금으로 훑음)·스트림이 이미 t면 아무것도 안 함, 아니면 리더를 t에서 K = 0으로(_restart_stream — pos 무변화,
        실패는 그 함수의 죽음 길 그대로). 세우기로 한 뒤에는 '조용한 시간' 예약이 아님(다음 read가 취소하지 않음 — 이미 세우는 중).
        예약 표지는 끝난 뒤에 지움(세우는 동안 보관의 read가 같은 t를 다시 띄우지 않게)."""
        try:
            with self._seek_mutex:
                with self._lock:
                    session, store = self._session, self._store
                    if cancel.is_set() or session is None or store is None or self._target is not None:
                        return
                    if self._stream_pos == t:
                        return
                    shown = self._pos - 1
                    if h264_cache_rules.park_at(shown, self._stream_pos, self._count, store.frontier(shown)) is None:
                        return
                    if self._park_cancel is cancel:
                        self._park_quiet = False
                # 시간은 재지 않음(앞으로 고르기를 흐리지 않게) — 미리 띄우기의 _prep과 같음
                self._restart_stream(session, t, t)
        finally:
            with self._lock:
                if self._park_cancel is cancel:
                    self._park_cancel, self._park_target = None, None

    # ------------------------------------------------------------ 4K H.264 보관 (모듈 설명의 '탐색' ⓪·'메모리')

    @property
    def memory_cache(self):
        """이 캡처의 보관(NativeFrameStore) — 없으면 None. 읽기 전용(시험·기록용)."""
        return self._store

    @property
    def memory_filler(self):
        """이 캡처의 채움기(native_cache_filler.CacheFiller) — 보관이 없으면 None. 읽기 전용(시험·기록용)."""
        return self._filler

    def start_memory_cache(self):
        """(GUI 스레드, 여러 번 불러도 됨) 보관을 만듦 — 닫힘·죽음·이미 있음이면 아무것도 안 함, 설정이 끔(mac_h264_cache.active() 거짓)이면
        아무것도 안 함, 대상이 아니면(h264_cache_rules.target_reason) 기록 한 줄만(캡처마다 한 번). 만들면 장부에 올리고(몫·창이 정해짐)
        채움기(native_cache_filler.CacheFiller — 자기 애셋·리더는 _fill_session_factory, 쉬는 때는 NATIVE_READS, 스레드는 _track)를 만들고
        GC 길(weakref.finalize — 캡처를 쥐지 않는 _close_memory_cache: 채움기 stop + store.close)을 건 뒤 기록 한 줄, 그다음 채움기를 띄움.
        같은 파일의 맡긴 보관(native_store_handover.SLOT — 열쇠가 같음, 모듈 설명의 '같은 파일을 다시 열면')이 있으면 만들지 않고 그것을
        넘겨받음: 장부에 다시 올리지 않고, 위치를 이 캡처의 자리로 적고, 새 채움기는 옛 채움기 스레드가 끝난 뒤(after) 빈 곳만 채움 —
        기록은 `이어받음: <장수>장 <GB> — <파일>` (맡긴 뒤 안전장치에 걸린 보관은 SLOT.take가 닫고 None — 새로 만듦). 꺼내거나 만든 보관이
        이 캡처의 것이 되기 전에 예외(채움기 만들기 등)면 그 보관을 닫고 예외는 그대로 올림 — 맡김 자리에도 캡처에도 없는 보관을 남기지 않음."""
        with self._lock:
            if self._session is None or self._store is not None:
                return
        if not mac_h264_cache.active():
            return
        name = os.path.basename(self._path)
        reason = h264_cache_rules.target_reason(self.codec, self._width)
        if reason is not None:
            if not self._store_reason_noted:
                self._store_reason_noted = True
                print(f"{mac_h264_cache.LOG_PREFIX} 쓰지 않음 — {reason}: {name}", flush=True)
            return
        store = None
        owned = False  # 보관이 이 캡처의 것이 됨(_store·채움기·GC 길을 다 건 뒤) — 그 전의 예외면 꺼냈거나 만든 보관을 여기서 닫음
        try:
            parked = native_store_handover.SLOT.take(self.memory_handover_key())  # 같은 파일의 맡긴 보관 (없으면 None)
            if parked is not None:
                store = parked.store  # 장부에는 맡긴 동안에도 올라 있음 — 다시 올리지 않음
            else:
                store = NativeFrameStore(self.frame_bytes, self._count, name, dispose=_dispose_frames)  # 뺀 프레임은 놓기 스레드가 놓음
                REGISTRY.register(store)  # 내놓기 전에 몫·창을 받음 (read가 빈 창을 보지 않게)
            tags = native_cache_filler.SessionTags(frame=_FRAME, end=_END, failed=_FAILED, timeout=_TIMEOUT, stopped=_STOPPED)
            sessions = _fill_session_factory(self._fw, self._path, self._probe, self._movie.color, self._opened, self._stamp_problem)
            filler = native_cache_filler.CacheFiller(store, sessions, NATIVE_READS, name, tags=tags,
                                                     changed=_change_probe(self._opened, self._stamp_problem, self._path), track=_track,
                                                     after=None if parked is None else parked.previous)
            with self._lock:
                lost = self._session is None or self._store is not None  # 만드는 사이 다른 스레드가 닫음·다른 보관이 생김
                if not lost:
                    if parked is not None:  # 넘겨받은 보관의 위치는 옛 캡처의 자리 — 이 캡처가 보이는 자리로 (창은 기존 규칙이 따라감)
                        store.note_position(self._shown_index_locked())
                    # atexit은 기본(True) 그대로 — 세션의 GC 길(weakref.finalize(self, session.stop))과 같은 정책 (task-6 보고)
                    finalizer = weakref.finalize(self, _close_memory_cache, filler, store)
                    self._store, self._filler, self._store_finalizer = store, filler, finalizer
                    owned = True
        except BaseException:  # 꺼낸(또는 만든) 보관이 맡김 자리에도 이 캡처에도 없음 — wired 메모리를 쥔 채 남기지 않고 닫은 뒤 예외는 그대로
            if store is not None and not owned:
                store.close()
            raise
        if lost:
            store.close()
            return
        gb = frame_cache_budget.gb
        if parked is not None:
            print(f"{mac_h264_cache.LOG_PREFIX} 이어받음: {len(store)}장 {gb(store.held_bytes())} — {name}", flush=True)
        else:
            percent = mac_h264_cache.effective()[0]
            window, share = store.window, store.share
            frames = window.end - window.start
            kind = "전체" if window.whole(self._count) else "창"
            print(f"{mac_h264_cache.LOG_PREFIX} {kind} {frames}장 {gb(frames * self.frame_bytes)} (한도 {percent:g}% = "
                  f"{gb(REGISTRY.limit())}, 몫 {gb(share)}) — {name}", flush=True)
        filler.start()  # _lock 밖 — 그사이 stop_memory_cache가 돌았으면 채움기가 멈춤 표지를 보고 곧바로 끝남

    def _shown_index_locked(self):
        """(_lock 아래) 이 캡처가 지금 보이는 자리 — 목표(set)가 있으면 그것, 아니면 마지막으로 내준 번호(pos − 1, 아직 안 읽었으면 0)."""
        if self._target is not None:
            return self._target
        return max(self._pos - 1, 0)

    def memory_handover_key(self):
        """이 캡처가 연 파일의 넘겨받기 열쇠(native_store_handover.handover_key — 경로·연 때 모습·장수·크기·한 장 바이트·번호 속도·코덱).
        연 때 모습을 적어 두지 못했으면 None(같은 파일인지 확인할 수 없음 — 넘기지도 받지도 않음)."""
        return native_store_handover.handover_key(self._path, self._opened, count=self._count, width=self._width, height=self._height,
                                                  frame_bytes=self.frame_bytes, rate=self._probe.r, codec=self.codec)

    def park_memory_cache(self, successor):
        """(GUI 스레드 — open_file이 같은 쪽을 successor로 바꿔 끼우며 이 캡처를 놓기 직전; player_h264_cache._h264_cache_release_replaced)
        successor의 열쇠(native_store_handover.optional_key — 네이티브 캡처가 아니면 None)가 이 캡처의 열쇠와 같고, 보관이 살아 있고 안전장치로
        멈추지 않았으면 보관을 닫지 않고 맡김 → 표(ticket — 부른 쪽이 다음 Qt 차례에 SLOT.discard), 아니면 None(아무것도 안 함 — 뒤이은
        release가 지금처럼 보관을 닫음). 맡길 때: _lock 안에서 보관·채움기·GC 길·옮겨 두기 예약을 한꺼번에 떼고(죽음·다른 스레드의
        stop_memory_cache와 겹쳐도 먼저 뗀 쪽만), _lock 밖에서 GC 길을 detach(이 캡처가 나중에 GC돼도 넘긴 보관을 닫지 않게) → 채움기 stop
        (기다리지 않음 — 새 채움기가 그 스레드를 기다림) → 맡김 자리에(옛 채움기 스레드와 함께). 안전장치로 멈춘 보관을 넘기지 않는 까닭:
        다시 열기가 지금처럼 새로 채우는 길로 남게(넘기면 rearm 전까지 채우지 않음)."""
        key = self.memory_handover_key()
        if key is None or native_store_handover.optional_key(successor) != key:
            return None
        with self._lock:
            store, filler, finalizer = self._store, self._filler, self._store_finalizer
            if store is None or store.closed or store.guard_stopped:
                return None
            self._store = None
            self._filler = None
            self._store_finalizer = None
            self._cancel_park_locked()
        try:
            finalizer.detach()
            filler.stop()
            return native_store_handover.SLOT.park(key, store, filler.thread)
        except BaseException:  # 맡기지 못함 — 쥔 채 남기지 않고 지금처럼 닫은 뒤 예외는 그대로 (다시 부른 stop이 또 예외여도 닫음)
            _close_memory_cache(filler, store)
            raise

    def stop_memory_cache(self):
        """(어느 스레드에서나, 여러 번) 보관·채움기를 떼어(_lock 안에서는 참조만) _lock 밖에서 채움기를 멈추고(기다리지 않음 — 채움 스레드와
        그 리더는 스스로 끝남, 앱이 끝날 때는 등록부가 기다림) 보관을 닫음 — 손잡이를 놓고 장부에서 빠져 남은 보관이 몫을 다시 받음. GC 길도
        이것으로 끝남(finalize를 부르면 _close_memory_cache가 한 번 돌고 다시 돌지 않음). 옮겨 두기 예약도 취소(release·죽음도 이 길)."""
        with self._lock:
            finalizer, self._store_finalizer = self._store_finalizer, None
            self._store = None
            self._filler = None
            self._cancel_park_locked()
        if finalizer is not None:
            finalizer()

    def _read_from_store(self):
        """(read 안, _seek_mutex 밖 — _lock만) ⓪ 보관: 세션이 있고 보관이 있고 이번 번호(목표가 있으면 목표 — 0이어도, 없으면 pos)가 보관에
        있고 h264_cache_rules.serve_from_store가 참이면 위치를 한 칸 옮기고 (True, 그 프레임 — 같은 객체). 아니면 None(지금 길) —
        리더가 바로 그 번호에 서 있고(_stream_pos == n) 보관이 n부터 파일 끝까지 이어지지 않으면 보관에 있어도 None: 그 읽기는 리더가
        함(2.3.0과 같은 디코드 — 재시작 0; 판단은 _lock만으로 하므로 그사이 뒤 스레드가 리더를 옮기면 _read가 지금 규칙으로 다시 고름 —
        어느 쪽이든 번호를 확인한 n번 프레임). 리더·링·빠른 탐색 상태는 건드리지 않음 — 보관 밖의 다음 read는 지금 규칙이 고름.
        내줄 때 park_at이 자리를 고르면 _lock 밖에서 옮겨 두기를 예약(_schedule_park — 이어 읽기면 곧바로, 명시 이동이면 조용한 시간 뒤).
        어느 read든 맨 앞에서 '조용한 시간'을 기다리던 앞 예약을 취소(다음 읽기가 왔음 — 끄는 중에는 리더를 다시 세우지 않음)."""
        if self._store is None:  # 보관이 없는 캡처는 잠금도 잡지 않음 (지금 길 그대로)
            return None
        with self._lock:
            store = self._store
            if self._session is None or store is None:
                return None
            if self._park_cancel is not None and self._park_quiet:
                self._cancel_park_locked()
            target = self._target
            n = self._pos if target is None else target
            if n >= self._count:
                return None
            frame = store.get(n)
            if frame is None:
                return None
            frontier = store.frontier(n)  # 보관 끝 — 한 잠금으로 훑음
            if not h264_cache_rules.serve_from_store(n, self._stream_pos, self._count, frontier):
                return None  # 리더가 그 자리에 서 있음 — 스트림이 먼저 (재시작 0)
            self._arrive(n + 1, target)
            park = h264_cache_rules.park_at(n, self._stream_pos, self._count, frontier)
        if park is not None:  # 보관 끝으로 리더를 옮겨 둠 (모듈 설명의 '옮겨 두기' — _lock 밖)
            self._schedule_park(park, quiet=target is not None)
        return True, frame

    # ------------------------------------------------------------ cv2 계약

    def isOpened(self):  # noqa: N802 (cv2 이름)
        return self._session is not None

    def read(self):
        """다음 프레임 (계약은 모듈 설명). ⓪ 보관에 있으면(리더가 그 자리에 서 있지 않으면 — _read_from_store) _seek_mutex 없이 그것,
        아니면 길은 mac_fast_seek.route — 부품이 없거나 준비 전·실패면 지금 길 그대로. 내준 프레임의 번호를 보관의 위치로 (두 길 모두),
        이어 읽기(목표 없는 read = 재생)면 그 자리에서 창도 따라감(store.rewindow_if_needed — 창 모드에서 방금 본 프레임이 보관에 남게;
        창 밖은 잠금 밖에서 놓음, 창이 바뀌었으면 방금 내준 프레임을 새 창에 넣음). 명시 이동은 창을 다시 잡지 않음(쉬는 때 채움기의 몫 —
        멀리 끌었다 돌아와도 창이 남게). 보관이 없는 캡처는 is None 확인뿐. 예외를 내지 않음."""
        NATIVE_READS.enter()
        try:
            plain = self._store is not None and self._target is None  # 이어 읽기인가 — 보관이 있을 때만 봄 (창 따라가기)
            result = self._read_from_store()
            if result is None:
                with self._seek_mutex:
                    try:
                        result = self._read()
                    finally:
                        self._close_stashed_fetchers()
            else:
                self._close_stashed_fetchers()
            store = self._store
            if store is not None and result[0]:
                frame = result[1]
                index = frame.native.index
                store.note_position(index)
                if plain and store.rewindow_if_needed() and STORE_READER_FRAMES:
                    store.put(index, frame)  # 새 창의 그 자리 — 옛 창 밖이라 _pull의 put이 거절한 프레임(번호는 _pull이 확인; 이미 있으면 그대로)
            return result
        finally:
            NATIVE_READS.leave()

    def _read(self):
        """(read 안, _seek_mutex 아래)"""
        ready = self._fetcher is not None and self.fast_seek_state() == "ready"
        first = True
        while True:
            with self._lock:
                session, target = self._session, self._target
                if session is None:
                    return False, None
                n = self._pos if target is None else target  # 이번에 내줄 번호 (지연 탐색의 목표가 있으면 그것)
                fetcher = self._fetcher if ready else None
                usable = fetcher is not None and n < self._count  # 끝 자리는 지금처럼 캡처가 먼저 봄 (부품·reader_k0 없음)
                last = self._set_from - 1 if target is not None and self._set_from is not None else None
                way = mac_fast_seek.route(n, explicit=target is not None, stream_pos=self._stream_pos, in_ring=n in self._ring,
                                          fetcher_last=fetcher.last_index if usable else None, fetcher_ready=usable,
                                          after_fetch=usable and self._after_fetch, policy=self._policy, last=last,
                                          forward_run=self._forward_run,
                                          reader_cheaper=self._fwd_reader is True)
                if first and target is not None:  # 연달아 앞으로 — 한 read에 한 번 (부품 실패 뒤 다시 고를 때는 세지 않음)
                    self._forward_run = self._forward_run + 1 if last is not None and n > last else 0
                first = False
                if way == "ring":  # ② 링 — 그 프레임 그대로 (읽기 전용이라 복사 없음)
                    frame = self._ring[n]
                    self._arrive(n + 1, target)
                    return True, frame
                if way in ("fetch", "fetcher_last"):
                    cancel, self._prep_cancel = self._prep_cancel, None  # 새 부품 이동 — 앞 미리 띄우기 예약은 버림
                    if cancel is not None:
                        cancel.set()
                    self._cancel_park_locked()  # 보관이 아닌 명시 이동 — 옛 보관 끝으로 옮겨 두지 않음
                else:
                    ahead = n - self._stream_pos
                    if way == "stream":  # ① 스트림 위치 — 아래에서 꺼내 내줌
                        self._arrive(n, target)
                    if way == "reader_k0":
                        restart, backward = True, False
                    elif way == "discard":  # 섞기의 넓은 앞으로 버리기 창 (route가 0 < ahead ≤ MIXED_FORWARD_MAX를 봄)
                        restart, backward = False, False
                    else:
                        restart, backward = not 0 < ahead <= NATIVE_SEEK_FORWARD_MAX, ahead < 0
                    if ahead and restart:  # 리더를 다시 세움 — 옮겨 두기 예약은 버림(두 번 세우지 않게)
                        self._cancel_park_locked()
                    if ahead and restart and n >= self._count:  # 끝 자리로의 먼 탐색: 리더를 띄우지 않고 끝 (cv2처럼 pos = count)
                        self._arrive(n, target)
                        return False, None
            if way not in ("fetch", "fetcher_last"):
                if ahead:  # ③ 앞으로 버리기 / ④ 재시작(뒤로면 미리 채움; reader_k0는 n에서 K = 0) — 끝나면 스트림 위치 == n (①)
                    began = time.perf_counter()
                    session = self._seek(session, n, target, restart, backward=backward)
                    if session is None:
                        return False, None
                    result = self._pull(session, deliver=True)
                    if restart and not backward and result[0]:  # K = 0 재시작에 걸린 시간 (섞기의 앞으로 고르기)
                        self._note_cost(restart_ms=(time.perf_counter() - began) * 1000)
                    return result
                return self._pull(session, deliver=True)
            try:
                began = time.perf_counter()
                frame = fetcher.fetch(n)
                if way == "fetch" and last is not None and n > last:  # 앞으로 부품 이동만 (같은 것을 견줌 — 뒤로는 같은 GOP 안이면 25~80ms)
                    self._note_cost(fetch_ms=(time.perf_counter() - began) * 1000)
                if frame.native.index != n:
                    raise RuntimeError(f"부품이 {n}번이 아니라 {frame.native.index}번 프레임을 줬습니다")
            except Exception as exc:  # 그 요청은 지금 길로 정확히 (아래 루프가 다시 고름 — 부품 없음)
                reason = exc.reason if hasattr(exc, "reason") and isinstance(exc.reason, str) else f"{type(exc).__name__}: {exc}"
                self._fast_seek_failed(f"{n}번 프레임 — {reason}", traceback.format_exc())
                ready = False
                continue
            with self._lock:
                if self._session is not session:  # 꺼내는 사이 다른 스레드가 release함 (실패 아님)
                    return False, None
                self._arrive(n + 1, target)
                self._after_fetch = True
                if way == "fetch":
                    self.fetch_count += 1
            self._schedule_prep(n + 1)
            return True, frame

    def get(self, prop):
        self._close_stashed_fetchers()
        with self._lock:
            if self._session is None:
                return 0.0
            if prop == cv2.CAP_PROP_POS_FRAMES:
                return float(self._pos if self._target is None else self._target)
            values = {
                cv2.CAP_PROP_FPS: self._fps,
                cv2.CAP_PROP_FRAME_COUNT: self._count,
                cv2.CAP_PROP_FRAME_WIDTH: self._width,
                cv2.CAP_PROP_FRAME_HEIGHT: self._height,
            }
            return float(values.get(prop, 0.0))

    def set(self, prop, value):
        """CAP_PROP_POS_FRAMES의 목표를 기록하고 True — cv2·파이프처럼 0~count로 자르고 소수는 버림(NaN·무한은 0). get(POS_FRAMES)는
        곧바로 그 값, 실제 이동은 다음 read()가 한다 (지연). 닫힌·죽은 캡처, 다른 속성은 False. 숫자가 아니면 TypeError(부른 쪽 버그)."""
        number = float(value)
        target = min(max(int(number), 0), self._count) if math.isfinite(number) else 0
        self._close_stashed_fetchers()
        with self._lock:
            if self._session is None or prop != cv2.CAP_PROP_POS_FRAMES:
                return False
            self._set_from = self._pos if self._target is None else self._target
            self._target = target
            return True

    def release(self):
        """닫기 (여러 번 불러도 됨): 세션을 떼고 → 빠른 탐색 부품을 멈추고(stop_fast_seek — 다른 스레드면 떼어 놓기만) → 링을 비우고 →
        보관을 닫은 뒤(stop_memory_cache — 보관이 쥔 프레임은 놓기 스레드가 놓음: _dispose_frames, 기다리지 않음) 세션
        stop(정지 표지·큐 비움 — 읽기 스레드가 스스로 cancelReading하고 끝남, 기다리지 않음). 링이 보관보다 먼저인 까닭: 링의 프레임은
        거의 다 보관에도 있어, 보관이 아직 쥐고 있을 때 링을 비우면 그 프레임들이 여기(부른 스레드)서 놓이지 않고 보관과 함께 놓기
        스레드로 감(반대 순서면 놓기 스레드가 먼저 꺼낸 프레임이 링을 비울 때 부른 스레드에서 놓임). 호출자가 쥔 프레임은 그대로 읽힌다
        (자기 keepalive가 버퍼를 쥠)."""
        with self._lock:
            session, self._session = self._session, None
            self._pos, self._target, self._stream_pos = 0, None, 0
            self._set_from, self._forward_run = None, 0
            finalizer = self._finalizer
        self.stop_fast_seek()
        with self._lock:
            self._ring.clear()
        self.stop_memory_cache()
        if session is not None:
            finalizer()

    # ------------------------------------------------------------ 안

    def _arrive(self, pos, target):
        """(_lock 안) 이동을 마침: pos를 정하고 이번 read가 실행한 목표를 지움 (그사이 다른 목표가 기록됐으면 그것은 다음 read의 몫)."""
        self._pos = pos
        if target is not None and self._target == target:
            self._target = None

    def _seek(self, session, n, target, restart, backward):
        """(read 안, _lock 밖) 스트림을 n번으로: restart면 ④ 재시작(_restart — 뒤로면 n − K부터) 뒤, 스트림 위치가 n이 될 때까지 꺼내
        버림(③·미리 채우기 — 버린 것도 링에). → 이동을 마친 세션, 또는 None (그사이 release / 죽음 — 알림까지 끝냄)."""
        if restart:
            session = self._restart(session, n, backward)
            if session is None:
                return None
        while True:
            with self._lock:
                if self._session is not session:
                    return None
                if self._stream_pos == n:
                    self._arrive(n, target)
                    return session
            if not self._pull(session, deliver=False)[0]:  # 버리기 — 목표 앞의 끝은 도중 실패
                return None

    def _restart(self, old, target, backward):
        """(read 안, _lock 밖) 리더 재시작 (모듈 설명의 '리더 churn'): start = target − K부터 _restart_stream — pos는 목표로(미리 채우는
        동안 다른 스레드의 get(POS_FRAMES)가 목표 앞 번호를 보지 않게). → 새 세션, 또는 None."""
        start = target - min(self.keep_behind if backward else 0, target)
        return self._restart_stream(old, start, target, pos=target)

    def _restart_stream(self, old, start, target, pos=None):
        """(_lock 밖 — read 또는 미리 띄우기 스레드, 둘 다 _seek_mutex 아래) 옛 세션을 먼저 멈추고 그 읽기 스레드가 cancelReading하고
        리더를 놓고 끝나기를 기다린 뒤(보통 한 장 디코드 이하 — NATIVE_READ_TIMEOUT_S를 넘으면 멈춘 저장소로 보고 죽음) start부터 새 세션 →
        캡처의 세션·GC 안전망을 바꾸고 링을 비우고 스트림 위치를 start로(pos가 있으면 pos도 — 미리 띄우기는 건드리지 않음), 스트림을 다시
        맞췄으므로 '부품 뒤' 표지를 내림. target은 사유 글의 탐색 목표. → 새 세션, 또는 None (옛 리더가 멈추지 않음·새 리더를 시작하지
        못해 죽음 — 알림까지 끝냄 / 그사이 release됨). 밖으로 예외를 내지 않는다 (B 방식)."""
        old.stop()
        timeout = NATIVE_READ_TIMEOUT_S
        if not old.closed.wait(timeout):
            self._die_unless_released(old, f"{target}번 프레임으로 탐색하려는데 옛 리더({old.start}번부터)가 {timeout:g}초 안에 멈추지 "
                                           "않았습니다 (copyNextSampleBuffer가 돌아오지 않음 — 저장소가 멈췄을 수 있음)")
            return None
        try:
            new = _ReaderSession(self._fw, self._movie, start)
        except Exception as error:
            headline = f"{target}번 프레임으로 탐색하려고 AVAssetReader를 {start}번부터 다시 시작하지 못했습니다"
            try:
                reason = f"{headline}:\n{traceback.format_exc().rstrip()}"
            except Exception:  # 사유 글을 만들다 실패해도 read 밖으로 내지 않음
                reason = f"{headline} ({type(error).__name__})"
            self._die_unless_released(old, reason)
            return None
        with self._lock:
            swapped = self._session is old
            if swapped:
                self._session = new
                old_finalizer, self._finalizer = self._finalizer, weakref.finalize(self, new.stop)
                self._ring.clear()
                self._stream_pos = start
                if pos is not None:
                    self._pos = pos
                self._after_fetch = False
                self.restart_count += 1
        if not swapped:  # 띄우는 사이 다른 스레드가 release함
            new.stop()
            return None
        old_finalizer()  # 옛 세션의 GC 안전망을 뺌 (stop은 이미 했으므로 다시 불려도 무해)
        return new

    def _die_unless_released(self, session, reason):
        """(read 안, _lock 밖) session이 아직 캡처의 세션이면 죽음 전이와 뒤처리(_die) — 그사이 release됐으면 아무것도 안 함."""
        with self._lock:
            dying = self._session is session
            if dying:
                self._session = None  # 죽음 전이
                self.is_dead = True
        if dying:
            self._die(reason)

    def _pull(self, session, deliver):
        """(read 안) 세션에서 다음 프레임 하나를 꺼내(기다리는 동안 _lock 없음) 번호를 확인하고(스트림 위치와 같아야 하고 count 앞이어야
        함) 링에 보관, 스트림 위치 +1 — deliver면 호출자에게(pos도 전진), 아니면 버리기. → (True, 프레임) · 버리기면 (True, None) /
        (False, None): 정상 끝(스트림 위치 == count에서 리더가 끝남) · 그사이 release · 도중 실패(여기서 죽음 전이와 알림까지)."""
        outcome, value = session.take(NATIVE_READ_TIMEOUT_S)
        with self._lock:
            if self._session is not session:  # 기다리는 사이 다른 스레드가 release함 (일부러 끝냄 — 실패 아님)
                return False, None
            expected = self._stream_pos
            if outcome == _FRAME and expected < self._count and value.native.index == expected:
                self._ring[expected] = value
                store = self._store
                if store is not None and STORE_READER_FRAMES:  # 창·몫 검사는 보관이 (밖이면 넣지 않음)
                    store.put(expected, value)
                while len(self._ring) > self.keep_behind:
                    self._ring.popitem(last=False)
                self._stream_pos = expected + 1
                if not deliver:
                    return True, None
                self._pos = expected + 1
                self._after_fetch = False  # 스트림에서 내줌 — 스트림이 보이는 자리와 맞음
                return True, value
            if outcome == _END and expected == self._count:  # 정상 끝: cv2처럼 pos 그대로, 열린 채
                return False, None
            reason = self._failure_reason(session, outcome, value)
            self._session = None  # 죽음 전이 — 이 줄에 닿는 것은 세션마다 한 번
            self.is_dead = True
        del value
        self._die(reason)
        return False, None

    def _failure_reason(self, session, outcome, value):
        """(_lock 안) 세션에서 꺼내다 본 도중 실패의 원인 글 — 리더 시작 번호와 그 리더가 준 장 수로 말한다."""
        expected = self._stream_pos
        got = f"{session.start}번 프레임부터 연 리더가 {expected - session.start}장을 준 뒤"
        if outcome == _FRAME:
            if expected >= self._count:
                return f"리더가 파일의 프레임 수 {self._count}보다 많은 프레임을 줬습니다 ({got} — 넘침)"
            return (f"PTS에서 계산한 번호 {value.native.index}가 기대 번호 {expected}와 다릅니다 — 빠지거나 겹친 프레임 ({got})")
        if outcome == _END:
            return (f"리더가 {expected}번 프레임 앞에서 끝났습니다 — 받은 장 수가 파일의 프레임 수 {self._count}보다 적음 ({got}: "
                    "파일이 probe보다 짧거나 잘림)")
        if outcome == _FAILED:
            return f"{value}\n({got})"
        if outcome == _TIMEOUT:
            return f"리더가 {NATIVE_READ_TIMEOUT_S:g}초 동안 다음 프레임을 주지 않았습니다 ({got})"
        return f"리더 세션이 멈춰 있습니다 ({got})"

    def _die(self, reason):
        """죽음 전이 뒤의 뒤처리 (read가 _lock 밖에서 한 번): 링 비움 → 세션 stop(큐 비움 — 읽기 스레드가 cancelReading) → 기록 한 번 → 오류 창은 Qt
        루프에서 한 번. _lock을 스스로 잡으므로 _lock을 쥔 채 부르면 안 된다. 예외를 내지 않음 (read 안 — B 방식).
        연 뒤 파일이 다시 쓰였으면(다시 렌더링 — file_change) 오류 창 대신 쉬운 말의 알림 창(파이프의 _report_rewritten) — 탈출구
        안내는 없음(디코더를 바꿔도 같은 일 — 다시 열어야 함). 놓는 차례는 세션(부른 쪽이 뗌) → 빠른 탐색 부품 → 링 → 보관(링이 먼저인
        까닭은 release 설명 — 보관의 프레임은 놓기 스레드가 놓음)."""
        try:
            self.stop_fast_seek()
        except Exception:
            _last_resort(f"빠른 탐색 부품을 멈추지 못했습니다: {self._path}")
        with self._lock:
            self._ring.clear()  # 죽은 캡처는 더 읽지 않음 — 잠긴 버퍼(4K ProRes 8장 ~266MB, 4K H.264 16장 ~531MB)를 붙들지 않게
            self._target = None
            finalizer = self._finalizer
        try:
            self.stop_memory_cache()
        except Exception:
            _last_resort(f"H.264 보관을 닫지 못했습니다: {self._path}")
        try:
            finalizer()
        except Exception:
            _last_resort(f"AVAssetReader를 멈추지 못했습니다: {self._path}")
        try:
            # 연 뒤 파일이 다시 쓰였는지 (한도 안에서만 기다림 — file_change.CHECK_TIMEOUT_S). 견주지 못한 사유 한 줄은 머리 쪽에,
            # 그 트레이스백은 자세한 글의 앞에 (파이프의 _die와 같은 자리)
            note, unchecked, unchecked_trace = file_change.note_at_failure(self._opened, self._stamp_problem, self._path)
            context = f"{NATIVE_FAILURE_HEADLINE}.\n파일: {self._path}\n원인: {reason}" + (f"\n{unchecked}" if unchecked else "")
            details = ((f"{unchecked_trace}\n\n" if unchecked_trace else "") + _STACK_HEADER
                       + "".join(traceback.format_stack()).rstrip())
            technical = None if note is None else f"{NATIVE_FAILURE_HEADLINE}.\n원인: {reason}\n\n{details}"
        except Exception:
            _last_resort(f"{NATIVE_FAILURE_HEADLINE} — 알릴 글을 만들지 못했습니다: {self._path}\n원인: {reason}")
            return
        if note is None:
            _report_failure(context, details, self.codec)
            return
        movie_pipe_source._report_rewritten(NATIVE_LOG_PREFIX, note, technical)


def _close_memory_cache(filler, store):
    """보관의 끝 길 (stop_memory_cache·GC — weakref.finalize가 부름, park_memory_cache의 예외 길도): 채움기 stop(기다리지 않음) → store.close.
    stop이 예외여도 보관은 닫고(finally — wired 메모리를 쥔 채 남기지 않음) 그 예외는 그대로 올림: park_memory_cache의 예외 길은 맡기다
    실패한 같은 stop을 다시 부르므로, 그것이 또 예외면 예전에는 close를 건너뛰어 보관이 캡처에도 맡김 자리에도 없이 열린 채 남았음.
    캡처를 쥐지 않음(모듈 함수 — 인자는 채움기·보관뿐). 보관이 쥔 프레임은 store.close가 _dispose_frames에 넘김(부른 스레드에서 놓지 않음)."""
    try:
        filler.stop()
    finally:
        store.close()


def _interpreter_ending():
    """인터프리터가 끝나는 중인가 — 정리(sys.is_finalizing) 또는 그 앞의 atexit 단계(threading._shutdown이 메인 스레드를 '끝남'으로 둔
    뒤 — release 없이 남은 캡처의 weakref.finalize가 도는 때; 이 Python 3.10에서 sys.is_finalizing()은 그때 아직 거짓). 이때 띄운 뒤
    스레드는 아무도 기다리지 않아(app.finish_native_threads는 이미 지남) PyObjC 호출 안에서 정리를 만나면 프로세스가 죽음."""
    return sys.is_finalizing() or not threading.main_thread().is_alive()


def _dispose_frames(frames):
    """보관이 뺀 프레임 목록을 놓음 (NativeFrameStore의 dispose — 보관의 잠금 밖, 어느 스레드에서나: GUI의 release·창 다시 잡기·메뉴,
    채움 스레드의 안전장치, GC). 부른 스레드에서 놓지 않고 짧게 사는 데몬 스레드(native-vt-dispose-<장수> — _track에 올라 앱이 끝날 때
    기다려짐)에 목록째 넘김: 4K 한 장을 놓는 데 약 2ms(진짜 앱 측정 2026-12-05 — Intel Mac·합성 4K H.264: 꽉 찬 540장을 GUI 스레드에서
    닫으면 넘기기·종료가 1.1초 늘고, 재생 중 창을 다시 잡는 틱이 100ms를 넘었음)라 GUI 스레드의 일이 장수만큼 늘지 않게. 오래 사는 일꾼
    스레드는 두지 않음(끝나지 않는 스레드는 종료 때의 기다림을 한도까지 끌어 강제 종료를 부름). 그 자리에서 놓는 경우: DISPOSE_INLINE_MAX
    이하(스레드보다 쌈) · 인터프리터가 끝나는 중(_interpreter_ending — 기다려 줄 쪽이 없음) · 스레드를 띄우지 못함(자원 고갈, 또는
    등록부 잠금을 DISPOSE_TRACK_WAIT_S 안에 잡지 못함 — 이때만 기록(stderr) 한 줄 + 트레이스백). 예외를 내지 않음(read·release·죽음·
    finalizer 안). 넘긴 프레임은 보관의 장수·held_bytes에 이미
    없음 — 놓이기까지의 겹침은 남은 메모리 안전장치(시스템 값)가 봄. 놓는 일은 참조를 버리는 것뿐(손잡이의 keepalive가 풀리며 읽기 잠금을
    풀고 버퍼를 돌려줌 — 지금까지 부른 스레드에서 하던 그 일; 리더·AVFoundation은 건드리지 않음)."""
    count = len(frames)
    if count <= DISPOSE_INLINE_MAX or _interpreter_ending():
        frames.clear()
        return
    try:
        # 등록부 잠금은 잠깐만 기다림: 이 함수는 버려진 캡처의 GC finalizer에서도 불리고, 순환 GC는 아무 할당에서나 돌아 이 스레드가
        # 그 잠금을 쥔 채(다른 뒤 스레드를 등록하는 도중)일 수 있음 — 다시 들어갈 수 없는 잠금이라 한도 없이 기다리면 영영 멈춤
        thread = threading.Thread(target=_dispose_main, args=(frames,), name=f"{NATIVE_DISPOSE_THREAD}-{count}", daemon=True)
        _track(thread, wait_s=DISPOSE_TRACK_WAIT_S).start()
    except BaseException:
        try:
            trace = traceback.format_exc().rstrip()
        except BaseException:
            trace = "(트레이스백을 만들지 못함)"
        frames.clear()  # 그 자리에서 놓음 — 쥔 채 남기지 않음
        try:
            print(f"{mac_h264_cache.LOG_PREFIX} 보관에서 뺀 프레임 {count}장을 놓을 스레드를 시작하지 못해 그 자리에서 놓음\n{trace}",
                  file=sys.stderr, flush=True)
        except BaseException:
            _last_resort(f"보관에서 뺀 프레임 {count}장을 놓을 스레드를 시작하지 못해 그 자리에서 놓음")


def _dispose_main(frames):
    """놓기 스레드 본문: 목록에서 한 장씩 꺼내 버리고(마지막 참조면 여기서 손잡이가 죽음) 장마다 GIL을 내줌(time.sleep(0) — 한 장 놓기가
    약 2ms라 그사이 GUI 스레드가 GIL을 오래 기다리지 않게). 본문 전체를 막아 예외는 기록(stderr) + 트레이스백 — 스레드 밖으로 내지 않음
    (손잡이의 __del__이 낸 예외는 파이썬이 'Exception ignored in …'으로 stderr에 드러냄 — 지금과 같음)."""
    try:
        while frames:
            frames.pop()
            time.sleep(0)
    except BaseException:
        try:
            print(f"{mac_h264_cache.LOG_PREFIX} 보관에서 뺀 프레임을 놓다 예외가 났습니다:\n{traceback.format_exc().rstrip()}",
                  file=sys.stderr, flush=True)
        except BaseException:
            _last_resort("보관에서 뺀 프레임을 놓다 예외가 났습니다")


class _FillSessions:
    """채움기의 세션 공장 (_fill_session_factory가 만듦) — 처음 부를 때(채움 스레드에서) 재생 캡처와 따로 자기 _Movie(자기 애셋)를 열고
    그 색 칸을 캡처의 ColorSlot으로 바꿔 끼움(손잡이의 색 칸이 재생 프레임과 같은 객체 — 와이프·색 기준이 같음), 그 뒤 부를 때마다
    _ReaderSession(fw, movie, start). 재생 캡처의 애셋·리더를 쓰지 않고 캡처도 쥐지 않음(fw·경로·probe·색 칸·연 때의 파일 모습만).
    movie: 연 애셋(시험용 — 열기 전 None). 리더(cancelReading)는 세션의 읽기 스레드만 만짐 — 이 공장은 띄우기만.

    같은 파일인가(끝 검토 I-6): 이 애셋은 캡처보다 늦게(첫 쉬는 때·끔 → 켬 뒤) 같은 경로를 새로 여므로, 그사이 파일이 다시 쓰였으면
    (다시 렌더링) 캡처가 연 판과 다른 판을 열게 됨 — 보관에 두 판이 섞이지 않게 세션을 띄우기 전마다 캡처가 연 때의 모습(opened —
    file_change.stamp_at_open)과 견줌(file_change.change_since): 바뀌었으면 열지 않고 native_cache_filler.FillFailure(사유 — 채움기가 기록
    한 번, 트레이스백 없음). 견주지 못하면(열 때 모습을 적어 두지 못함 — problem, 지금 stat 실패) 첫 열기는 거절(확인하지 못한 채 다른
    판을 섞지 않음), 이미 연 애셋의 다음 세션은 그대로 띄움(확인하지 못함은 '바뀜'이 아님 — 쥐는 동안의 감시가 따로 봄). 연 애셋의
    크기가 probe와 다르면 그것도 거절(캡처의 생성자와 같은 확인)."""

    def __init__(self, fw, path, probe, color, opened, problem):
        self._fw = fw
        self._path = path
        self._probe = probe
        self._color = color
        self._opened = opened
        self._problem = problem
        self.movie = None

    def __call__(self, start):
        first = self.movie is None
        self._refuse_changed_file(first)
        if first:
            movie = _Movie(self._fw, self._path, self._probe.r, probe=self._probe)
            if (movie.width, movie.height) != (self._probe.width, self._probe.height):
                raise native_cache_filler.FillFailure(
                    f"채움 리더가 연 영상의 크기 {movie.width}×{movie.height}가 ffprobe의 {self._probe.width}×{self._probe.height}와 "
                    "다릅니다 — 열지 않습니다")
            movie.color = self._color
            self.movie = movie
        return _ReaderSession(self._fw, self.movie, start)

    def _refuse_changed_file(self, first):
        """캡처가 연 뒤 파일이 바뀌었으면 FillFailure (클래스 설명). first: 아직 자기 애셋을 열지 않음 — 견주지 못해도 거절."""
        if self._opened is None:
            if first:
                raise native_cache_filler.FillFailure(
                    f"캡처가 연 파일과 같은 파일인지 확인할 수 없어 채움 리더를 열지 않습니다 — {self._problem}")
            return
        try:
            change = file_change.change_since(self._opened, self._path)
        except Exception as exc:  # 지금 확인하지 못함 (저장소 끊김·권한)
            if first:
                raise native_cache_filler.FillFailure(
                    f"연 뒤 파일이 그대로인지 확인하지 못해 채움 리더를 열지 않습니다 — {type(exc).__name__}: {exc}") from exc
            return
        if change is not None:
            raise native_cache_filler.FillFailure(f"연 뒤 파일이 바뀌어 채움 리더를 열지 않습니다 ({change})")


def _fill_session_factory(fw, path, probe, color, opened, problem):
    """채움기에 넘기는 세션 공장 — 부르면(시작 번호) 자기 애셋 위의 _ReaderSession (_FillSessions). opened·problem: 캡처가 연 때의 파일
    모습과 적어 두지 못한 사유(file_change.stamp_at_open이 준 둘)."""
    return _FillSessions(fw, path, probe, color, opened, problem)


def _change_probe(opened, problem, path):
    """채움기에 넘기는 '연 뒤 파일이 바뀌었는지' 함수 (CacheFiller의 changed — 쥐는 동안의 감시가 채움 스레드에서 부름): 그대로면 None,
    바뀌었으면 바뀐 것의 글(file_change.change_since), 확인하지 못하면 예외(지금 stat 실패는 그 OSError, 열 때 모습을 적어 두지 못했으면
    그 사유의 RuntimeError — 채움기가 '확인하지 못함'으로 한 번 기록하고 보관은 그대로 둠). 캡처를 쥐지 않음(모습·사유·경로만)."""
    def changed():
        if opened is None:
            raise RuntimeError(problem)
        return file_change.change_since(opened, path)
    return changed


def _start_background(capture, main, slot, n, cancel, thread_name, failure):
    """(미리 띄우기·옮겨 두기 예약) main(weakref(capture), n, cancel)을 짧은 데몬 스레드 '<thread_name>-<n>'으로 띄움(_track). 띄우지 못하면
    (RuntimeError: can't start new thread 등) 밖으로 내지 않고 capture의 slot(예약 표지 칸)이 아직 cancel이면 지우고 기록(failure + 파일) +
    트레이스백. capture는 그 칸·_lock·_path만 씀."""
    try:
        _track(threading.Thread(target=main, args=(weakref.ref(capture), n, cancel), name=f"{thread_name}-{n}", daemon=True)).start()
    except Exception:
        with capture._lock:
            if getattr(capture, slot) is cancel:
                setattr(capture, slot, None)
        print(f"{failure} — {capture._path}\n{traceback.format_exc().rstrip()}", file=sys.stderr, flush=True)


def _run_background(capture_ref, n, cancel, quiet_s, step, prefix, what):
    """미리 띄우기·옮겨 두기 스레드 본문: quiet_s초 동안 취소가 없으면(0이면 곧바로) 캡처(살아 있으면)의 메서드 step(이름)(n, cancel). 본문
    전체를 막아 예외는 기록(stderr — prefix what 예외가 났습니다) + 트레이스백 — 스레드 밖으로 내지 않음."""
    try:
        if quiet_s and cancel.wait(quiet_s):
            return
        capture = capture_ref()
        if capture is not None:
            getattr(capture, step)(n, cancel)  # 부를 때 찾음 — 시험이 캡처의 메서드를 바꿔 끼움
    except BaseException:
        try:
            print(f"{prefix} {what} 예외가 났습니다:\n{traceback.format_exc().rstrip()}", file=sys.stderr, flush=True)
        except BaseException:
            _last_resort(f"{what} 예외가 났습니다")


def _prep_main(capture_ref, n, cancel):
    """미리 띄우기 스레드 본문: PREP_QUIET_S(부를 때의 모듈 값) 동안 취소가 없으면 캡처(살아 있으면)의 _prep (_run_background)."""
    _run_background(capture_ref, n, cancel, mac_fast_seek.PREP_QUIET_S, "_prep", mac_fast_seek.LOG_PREFIX,
                    f"리더를 {n}번에 미리 띄우다")


def _park_main(capture_ref, t, cancel):
    """옮겨 두기 스레드 본문(이어 읽기의 보관 적중 — 재생): 곧바로 캡처(살아 있으면)의 _park (_run_background — 기다림 없음)."""
    _run_background(capture_ref, t, cancel, 0, "_park", mac_h264_cache.LOG_PREFIX,
                    f"리더를 보관 끝({t}번)으로 옮겨 두다")


def _park_quiet_main(capture_ref, t, cancel):
    """옮겨 두기 스레드 본문(명시 이동의 보관 적중 — 끄는 중): PREP_QUIET_S(부를 때의 모듈 값 — 미리 띄우기와 같은 값) 동안 취소(다음
    read·release·죽음)가 없을 때만 캡처(살아 있으면)의 _park — 끄는 동안에는 리더를 다시 세우지 않음."""
    _run_background(capture_ref, t, cancel, mac_fast_seek.PREP_QUIET_S, "_park", mac_h264_cache.LOG_PREFIX,
                    f"리더를 보관 끝({t}번)으로 옮겨 두다")


def _report_failure(context, details, codec="prores"):
    """도중 실패 알림 — 어느 스레드에서 불러도 되고 예외를 내지 않는다 (movie_pipe_source._report_failure와 같은 모양, 머리만 다름).
    기록(stderr — 빌드 앱은 기록 파일)에는 지금 바로 한 번: context + details 전부. 오류 창은 QApplication이 있으면 GUI 스레드의 Qt
    루프로 미뤄 한 번(파이프의 전달자 _window_relay — 프로세스에 하나): error_window.with_details(context, details) + 끝 줄 탈출구 안내(그 코덱의 것).
    QApplication이 없으면(Qt 없는 쓰임) 기록만."""
    try:
        print(f"{NATIVE_LOG_PREFIX} {context}\n\n{details}", file=sys.stderr, flush=True)
        from PyQt5.QtCore import QCoreApplication

        if QCoreApplication.instance() is not None:
            from yesoncheck import error_window, movie_pipe_source

            text = f"{error_window.with_details(context, details)}\n\n{native_escape_hint(codec)}"
            movie_pipe_source._window_relay().requested.emit(text)
    except Exception:
        _last_resort(context)


def _last_resort(message):
    """(except 블록 안에서) 알리다 또 실패함: 원래 stderr(sys.__stderr__)에 message와 그 예외의 트레이스백. 원래 stderr가 없거나 거기
    쓰는 것마저 실패하면 더 남길 곳이 없다 — 올리면 read()에서 예외가 나가므로(B 방식) 올리지 않는다. 알림 사슬의 끝."""
    stream = sys.__stderr__
    if stream is None:
        return
    try:
        stream.write(f"{NATIVE_LOG_PREFIX} 오류를 알리지 못했습니다 — {message}\n{traceback.format_exc()}\n")
        stream.flush()
    except Exception:  # 남길 곳이 없음 (위 docstring)
        pass


def open_native_capture(path, probe):
    """path를 네이티브 캡처로 열고 기록 한 줄을 남김 — `[재생] 네이티브(VideoToolbox): <이름> (prores 3840×2160 24fps, 프레임 334,
    32BGRA, hw=yes|no|?)` (기록에 이 줄이 있으면 네이티브 경로). 게이트는 부른 쪽 몫. 못 열면 NativeCaptureError (기록 줄 없음)."""
    capture = NativeVTCapture(path, probe)
    hw = HW_LABELS[capture.hardware_decode_supported]
    print(f"{NATIVE_LOG_PREFIX} {os.path.basename(path)} ({probe.codec} {probe.width}×{probe.height} {float(probe.avg):g}fps, "
          f"프레임 {probe.nb_frames}, 32BGRA, hw={hw})")
    return capture
