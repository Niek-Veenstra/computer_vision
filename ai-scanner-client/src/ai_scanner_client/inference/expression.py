"""Conservative candidate selection and exponent-aware expression assembly."""

from ai_scanner_client.models import DetectedSymbol


class ExpressionAssembler:
    def __init__(self, relation_classifier, *, confidence_threshold=0.6, max_neighbors=4):
        self._classifier = relation_classifier
        self._threshold = confidence_threshold
        self._max_neighbors = max_neighbors

    @staticmethod
    def _center(box):
        return ((box.left+box.right)/2, (box.top+box.bottom)/2)

    def candidate_pairs(self, detections: list[DetectedSymbol]):
        pairs = []
        for i, source in enumerate(detections):
            sx, sy = self._center(source.box)
            sh = source.box.bottom-source.box.top
            candidates = []
            for j, target in enumerate(detections):
                tx, ty = self._center(target.box)
                th = target.box.bottom-target.box.top
                dx = tx-sx
                if i == j or dx <= 0 or dx > 4*max(sh, th) or abs(ty-sy) > 1.5*max(sh, th):
                    continue
                # Reject a skipped intervening symbol on the connecting baseline.
                blocked = False
                for k, middle in enumerate(detections):
                    if k in (i, j):
                        continue
                    mx, my = self._center(middle.box)
                    if sx < mx < tx:
                        expected_y = sy+(ty-sy)*(mx-sx)/dx
                        if abs(my-expected_y) < 0.3*min(sh, th, middle.box.bottom-middle.box.top):
                            blocked = True
                            break
                if not blocked:
                    candidates.append((dx/max(sh, th)+abs(ty-sy)/max(sh, th), j))
            pairs.extend((i, j) for _, j in sorted(candidates)[:self._max_neighbors])
        return pairs

    def assemble(self, detections):
        if not detections:
            return '', [], []
        boxes = [[d.box.left, d.box.top, d.box.right, d.box.bottom] for d in detections]
        relations = self._classifier.predict_pairs(boxes, self.candidate_pairs(detections))
        incoming, outgoing = {}, {}
        for relation in sorted(relations, key=lambda r: (-r.confidence, r.source_index, r.target_index)):
            a, b, label = relation.source_index, relation.target_index, relation.label
            if label == 'NONE' or relation.confidence < self._threshold:
                continue
            if label == 'SUPERSCRIPT' and detections[a].prediction.label in {'+', '-', '*', '/', '='}:
                continue
            if b in incoming or (a, label) in outgoing:
                continue
            # Increasing x centers guarantee an acyclic directed structure.
            if self._center(detections[b].box)[0] <= self._center(detections[a].box)[0]:
                continue
            incoming[b] = a
            outgoing[a, label] = b
            relation.accepted = True
        warnings = []
        roots = sorted((i for i in range(len(detections)) if i not in incoming),
                       key=lambda i: (detections[i].box.top, detections[i].box.left))
        # A tree is traversed iteratively so a long scan cannot exceed recursion limits.
        def render(root):
            text, stack = [], [('node', root)]
            while stack:
                kind, value = stack.pop()
                if kind == 'text':
                    text.append(value)
                    continue
                symbol = detections[value].prediction.label
                if symbol == 'square_root':
                    text.append(chr(0x221A))
                    if (value, 'RIGHT') not in outgoing:
                        warnings.append('Wortelteken herkend, maar er is geen wortelinhoud gekoppeld.')
                elif symbol == '*':
                    text.append(r'\cdot ')
                elif symbol.isalnum() or symbol in {'+', '-', '/', '=', '(', ')', '[', ']', '.', ','}:
                    text.append(symbol)
                else:
                    text.append(r'\square')
                    warnings.append(f'Onbekend symbool: {symbol}')
                if (value, 'RIGHT') in outgoing:
                    stack.append(('node', outgoing[value, 'RIGHT']))
                if (value, 'SUPERSCRIPT') in outgoing:
                    stack.extend([('text', '}'), ('node', outgoing[value, 'SUPERSCRIPT']), ('text', '^{')])
            return ''.join(text)
        sequence = r'\quad '.join(render(root) for root in roots)
        if len(roots) > 1:
            warnings.append('Meerdere losse onderdelen: controleer ontbrekende of onzekere verbindingen.')
        return sequence, relations, list(dict.fromkeys(warnings))
