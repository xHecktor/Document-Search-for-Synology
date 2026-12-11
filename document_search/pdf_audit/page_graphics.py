"""Inspect drawn images and paths in PDF page coordinates."""
import re

from pypdf.generic import ArrayObject, ContentStream, DictionaryObject

IDENTITY = (1, 0, 0, 1, 0, 0)
PAINT_PATH = {b'S', b's', b'f', b'F', b'f*', b'B', b'B*', b'b', b'b*', b'sh'}
INLINE_KEYWORD = re.compile(rb'(?<!\S)BI(?=\s)')


def may_contain_inline_image(page):
    reference = page.get('/Contents')
    if reference is None:
        return False
    content = reference.get_object()
    streams = content if isinstance(content, ArrayObject) else (content,)
    for stream in streams:
        data = stream.get_object().get_data()
        if b'BI' in data and INLINE_KEYWORD.search(data):
            return True
    return False


def point(matrix, x, y):
    a, b, c, d, e, f = matrix
    return a * x + c * y + e, b * x + d * y + f


def compose(parent, child):
    a, b, c, d, e, f = parent
    g, h, i, j, k, l = child
    return a * g + c * h, b * g + d * h, a * i + c * j, b * i + d * j, a * k + c * l + e, b * k + d * l + f


def intersect(first, second):
    return max(first[0], second[0]), max(first[1], second[1]), min(first[2], second[2]), min(first[3], second[3])


def rectangle(matrix, x, y, width, height):
    return [point(matrix, x, y), point(matrix, x + width, y),
            point(matrix, x + width, y + height), point(matrix, x, y + height)]


def bounds(shape):
    x, y = zip(*shape)
    return min(x), min(y), max(x), max(y)


def image_area(matrix, clip):
    if clip[2] <= clip[0] or clip[3] <= clip[1]:
        return 0.0
    polygon = rectangle(matrix, 0, 0, 1, 1)
    # Clip the transformed image quadrilateral. A rotated image's bounding
    # box would overstate coverage when its corners extend outside the page.
    for axis, edge, direction in ((0, clip[0], 1), (1, clip[1], 1), (0, clip[2], -1), (1, clip[3], -1)):
        if not polygon:
            return 0.0
        clipped = []
        first = polygon[-1]
        inside = (first[axis] - edge) * direction >= 0
        for second in polygon:
            next_inside = (second[axis] - edge) * direction >= 0
            if next_inside != inside:
                fraction = (edge - first[axis]) / (second[axis] - first[axis])
                clipped.append(tuple(start + (end - start) * fraction for start, end in zip(first, second)))
            if next_inside:
                clipped.append(second)
            first, inside = second, next_inside
        polygon = clipped
    if not polygon:
        return 0.0
    return abs(sum(x1 * y2 - y1 * x2 for (x1, y1), (x2, y2) in zip(polygon, polygon[1:] + polygon[:1]))) / 2


def page_graphics(page):
    """Return drawn-image presence, largest visible image fraction, and path content."""
    media, crop = page.mediabox, page.cropbox
    visible = intersect(tuple(map(float, media)), tuple(map(float, crop)))
    width, height = visible[2] - visible[0], visible[3] - visible[1]
    if min(width, height) <= 0:
        return False, 0.0, False
    area = width * height
    has_image = has_paths = False
    largest = 0.0

    def inspect(stream, resources, matrix, clip, ancestors):
        nonlocal has_image, has_paths, largest
        if stream is None or len(ancestors) > 8:
            return
        xobjects = resources.get('/XObject', {})
        if hasattr(xobjects, 'get_object'):
            xobjects = xobjects.get_object()
        stack = []
        path_rectangle = None
        clip_path = False
        for operands, operator in stream.operations:
            if operator == b'q':
                stack.append((matrix, clip))
            elif operator == b'Q' and stack:
                matrix, clip = stack.pop()
            elif operator == b'cm' and len(operands) == 6:
                matrix = compose(matrix, tuple(map(float, operands)))
            elif operator == b're' and len(operands) == 4:
                path_rectangle = bounds(rectangle(matrix, *map(float, operands)))
            elif operator in {b'W', b'W*'}:
                clip_path = True
            elif operator in PAINT_PATH or operator == b'n':
                if clip_path and path_rectangle is not None:
                    clip = intersect(clip, path_rectangle)
                clip_path = False
                path_rectangle = None
                has_paths |= operator in PAINT_PATH
            elif operator == b'INLINE IMAGE':
                has_image = True
                largest = max(largest, image_area(matrix, clip))
            elif operator == b'Do' and operands and operands[0] in xobjects:
                item = xobjects[operands[0]].get_object()
                if item.get('/Subtype') == '/Image':
                    has_image = True
                    largest = max(largest, image_area(matrix, clip))
                elif item.get('/Subtype') == '/Form' and id(item) not in ancestors:
                    transform = compose(matrix, tuple(map(float, item.get('/Matrix', IDENTITY))))
                    form_box = item.get('/BBox')
                    form_clip = clip
                    if form_box:
                        x, y, right, top = map(float, form_box)
                        form_clip = intersect(clip, bounds(rectangle(transform, x, y, right - x, top - y)))
                    inspect(ContentStream(item, page.pdf), item.get('/Resources', resources).get_object(),
                            transform, form_clip, ancestors | {id(item)})

    resources = page.get('/Resources')
    inspect(page.get_contents(), resources.get_object() if resources else DictionaryObject(), IDENTITY, visible, set())
    return has_image, min(largest / area, 1.0), has_paths
