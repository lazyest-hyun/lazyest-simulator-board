# Compare two screenshots · 화면 비교

[**Open compare.html**](../compare.html) and choose **Download raw file** in GitHub’s file toolbar. Open the saved HTML in your browser. You can disconnect from the network first. The example is built in and runs without Python, a phone, an emulator or a pairing link.

[**화면 비교 파일 열기**](../compare.html)에서 GitHub의 **Download raw file** 버튼으로 HTML 파일을 받으세요. 저장한 파일을 브라우저로 열면 바로 예시가 나옵니다. 인터넷을 끊고 열어도 됩니다. 앱 설치나 기기 연결은 필요 없어요.

![Example comparison sheet. The departure moves from 08:10 to 08:40 and the pier changes from 03 to 06. The right panel marks the changed clock, time, pier and new notice.](comparison.png)

## Try the ferry example

Choose **Slide** to compare the new departure time and pier with the old ones. In **Changes only**, the clock also lights up. Set **Skip top (px)** to 64 to exclude the clock. Stripes show which rows were skipped. Use **Actual pixels** to inspect a small change.

Pick two static PNGs. Selecting your first image clears the example. Each file can be up to 12 MiB, 6 million pixels and 4,096 px on either side. Different dimensions produce a side-by-side sheet without a score.

For equal dimensions, a pixel counts once if the difference in any displayed RGB channel exceeds the tolerance. Both images are drawn over white. The percentage uses only the rows you compare. The rectangle uses coordinates in the original image, with (0, 0) at the top left. Font rendering in the example and browser color handling can affect counts.

**Save comparison PNG** includes both full views, even the skipped rows. Check for private information before sharing. The page leaves out filenames. **Clear all** removes the previews. Downloads already saved on disk remain.

## 배편 예시로 시작하기

**겹쳐 보기**에서 경계선을 움직여 보세요. 출발 시각은 8시 10분에서 8시 40분으로, 선착장은 3번에서 6번으로 바뀌었습니다. **차이 지도**에는 위쪽 시계도 밝게 표시됩니다. **위쪽 제외 (px)** 칸에 64를 넣으면 시계 부분은 빗금으로 바뀌고 계산에서 빠집니다. 작은 글자는 **원본 크기**로 확인하세요.

첫 파일을 선택하면 예시 두 장이 사라집니다. 움직이지 않는 PNG만 사용할 수 있습니다. 파일 한 장의 한도는 12 MiB, 600만 픽셀, 한 변 4,096 px입니다. 해상도가 다르면 두 장을 나란히 놓고 변화율은 표시하지 않습니다.

해상도가 같으면 흰 바탕에 그린 두 화면을 비교합니다. RGB 중 하나라도 차이가 허용차를 넘은 픽셀을 한 번씩 셉니다. 분모에는 비교한 줄만 넣습니다. 변경 범위의 좌표는 원본의 왼쪽 위 (0, 0)를 기준으로 합니다. 예시에 쓰인 글꼴과 브라우저의 색상 처리에 따라 수치가 달라질 수 있습니다.

**비교표 PNG 저장**을 누르면 계산에서 제외한 부분도 두 화면에 그대로 나옵니다. 공유 전에 개인 정보가 없는지 확인하세요. 파일명은 비교표에 넣지 않습니다. **모두 지우기**를 눌러도 이미 저장한 파일은 남습니다.

## For developers

The comparison page is independent of the [Mac companion](../README.md). It uses the files you choose in this tab. For the comparison logic and file limits, run `node --test test_compare.cjs` at the repository root. Check image decoding and PNG export separately in a browser.
