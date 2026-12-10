"""네 픽셀 좌표의 검증과 ROI 통계만 담당합니다. 외부 패키지는 사용하지 않습니다."""
import math
import statistics


def _cross(a, b, c):
    """점 c가 선분 a→b의 어느 쪽에 있는지 나타내는 외적입니다."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a, b, p):
    return (_cross(a, b, p) == 0 and min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
            and min(a[1], b[1]) <= p[1] <= max(a[1], b[1]))


def _intersects(a, b, c, d):
    """마주 보는 두 변이 교차하거나 겹치는 잘못된 사각형을 찾습니다."""
    x1, x2, x3, x4 = _cross(a, b, c), _cross(a, b, d), _cross(c, d, a), _cross(c, d, b)
    if x1 * x2 < 0 and x3 * x4 < 0:
        return True
    return any((_on_segment(a, b, c), _on_segment(a, b, d),
                _on_segment(c, d, a), _on_segment(c, d, b)))


def validate_roi(corners, rows, cols):
    """유효한 네 점을 불변 tuple로 반환합니다. 잘못된 입력은 ValueError입니다.

    x는 column, y는 row입니다. bool은 Python에서 int의 하위 타입이지만
    좌표로 허용하지 않으므로 type(value) is int로 검사합니다.
    """
    if type(rows) is not int or type(cols) is not int or rows <= 0 or cols <= 0:
        raise ValueError('rows and cols must be positive integers')
    if not isinstance(corners, (list, tuple)) or len(corners) != 4:
        raise ValueError('exactly four corners are required')
    points = []
    for point in corners:
        if (not isinstance(point, (list, tuple)) or len(point) != 2
                or any(type(v) is not int for v in point)):
            raise ValueError('each corner must contain two integer pixels')
        x, y = point
        if not (0 <= x < cols and 0 <= y < rows):
            raise ValueError('ROI corner is outside the image')
        points.append((x, y))
    if len(set(points)) != 4:
        raise ValueError('ROI corners must be distinct')
    a, b, c, d = points
    area2 = sum(points[i][0] * points[(i + 1) % 4][1]
                - points[(i + 1) % 4][0] * points[i][1] for i in range(4))
    if area2 == 0 or _intersects(a, b, c, d) or _intersects(b, c, d, a):
        raise ValueError('ROI must have nonzero area and no self-intersection')
    return tuple(points)


def roi_indices(corners, rows, cols):
    """픽셀 중심이 polygon 내부 또는 경계에 있는 flat index를 계산합니다.

    ROI 또는 해상도가 바뀔 때 한 번 계산하여 재사용합니다. 오목 사각형도
    처리하기 위해 사각형 전체를 채우지 않고 ray crossing 판정을 사용합니다.
    """
    points = validate_roi(corners, rows, cols)
    xmin, xmax = min(p[0] for p in points), max(p[0] for p in points)
    ymin, ymax = min(p[1] for p in points), max(p[1] for p in points)
    indices = []
    for row in range(ymin, ymax + 1):
        for col in range(xmin, xmax + 1):
            p = (col + 0.5, row + 0.5)
            inside = False
            for i, a in enumerate(points):
                b = points[(i + 1) % 4]
                if _on_segment(a, b, p):
                    inside = True
                    break
                if (a[1] > p[1]) != (b[1] > p[1]):
                    crossing_x = a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                    if p[0] < crossing_x:
                        inside = not inside
            if inside:
                indices.append(row * cols + col)
    return tuple(indices)


def compute_stats(scene, indices, min_valid_count=1, min_valid_ratio=0.0):
    """SDK flat 배열의 ROI에서 Intensity 평균, 평균 거리와 Raw Depth 중앙값을 구합니다.

    Depth의 잠정 유효 범위는 제조사 packet 문서의 1~262143입니다. 0은 제외하되
    Intensity=0은 정상 측정으로 유지합니다. 이 필터만으로 노면 분류의 신뢰도가
    확보되지는 않으며 실제 장비의 무효값·status와 대조해야 합니다.
    """
    if type(min_valid_count) is not int or min_valid_count < 1:
        raise ValueError('min_valid_count must be a positive integer')
    if (isinstance(min_valid_ratio, bool) or not isinstance(min_valid_ratio, (int, float))
            or not math.isfinite(min_valid_ratio) or not 0 <= min_valid_ratio <= 1):
        raise ValueError('min_valid_ratio must be between zero and one')
    count = scene.rows * scene.cols
    if count <= 0 or len(scene.depth_image) != count or len(scene.intensity_image) != count:
        raise ValueError('scene dimensions and arrays do not match')
    depths, intensity_sum = [], 0
    for i in indices:
        if type(i) is not int or not 0 <= i < count:
            raise ValueError('ROI index is outside the image')
        depth, intensity = scene.depth_image[i], scene.intensity_image[i]
        if type(depth) is not int or type(intensity) is not int or not 0 <= intensity <= 65535:
            raise ValueError('scene contains an invalid measurement type')
        if 0 < depth <= 262143:
            depths.append(depth)
            intensity_sum += intensity
    valid_count = len(depths)
    ratio = valid_count / len(indices) if indices else 0.0
    valid = valid_count >= min_valid_count and ratio >= min_valid_ratio
    return {'roi_pixels': len(indices), 'valid_pixels': valid_count, 'valid_ratio': ratio,
            'mean_intensity': intensity_sum / valid_count if valid else None,
            # Vendor packet range is in mm; publish the arithmetic mean in m.
            'mean_distance_m': sum(depths) / valid_count / 1000.0 if valid else None,
            'median_depth_raw': statistics.median(depths) if valid else None,
            'status': 'VALID' if valid else 'INSUFFICIENT_DATA'}
