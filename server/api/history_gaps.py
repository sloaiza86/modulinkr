"""Separa interrupciones respecto a la cadencia observada de las capturas."""

from statistics import median

def separated_buckets(rows, bucket_seconds):
    rows = list(rows)
    deltas = [b[0] - a[0] for a, b in zip(rows, rows[1:]) if b[0] > a[0]]
    cadence = median(deltas) if len(deltas) >= 2 else bucket_seconds
    gap_seconds = max(bucket_seconds, float(cadence) * 1.5)
    result = []
    previous = None
    for row in rows:
        if previous is not None and row[0]-previous > gap_seconds:
            result.append((previous+bucket_seconds, None, 0, 0, None, None))
        result.append(row)
        previous = row[0]
    return result


def compact_buckets(rows, seconds, maximum):
    """Se pondera cada promedio por el número de muestras de su vía."""
    from itertools import groupby

    def aggregate(group):
        lora = sum(row[2] for row in group)
        nbiot = sum(row[3] for row in group)
        mean = sum(row[1] * (row[2] + row[3]) for row in group) / (lora + nbiot)

        def via(index, count):
            if count and any(row[index + 2] is not None for row in group):
                return sum(row[index + 2] * row[index] for row in group if row[index]) / count

        return group[0][0], mean, lora, nbiot, via(2, lora), via(3, nbiot)

    runs = [list(group) for _, group in groupby(rows, key=lambda row: row[1] is None)]
    if len(runs) > maximum:
        # Si ni siquiera cabe un valor por tramo con sus separadores, se
        # calcula la cadencia a la resolución que permite la gráfica.
        width = int((rows[-1][0] - rows[0][0]) // (maximum - 1)) + 1
        data = (row for row in rows if row[1] is not None)
        groups = groupby(data, key=lambda row: int((row[0] - rows[0][0]) // width))
        coarse = [(rows[0][0] + index * width, *aggregate(list(group))[1:]) for index, group in groups]
        return separated_buckets(coarse, width), width

    # Los marcadores de interrupción también consumen presupuesto.
    width = 2
    while sum((len(run) + width - 1) // width for run in runs[::2]) + len(runs) // 2 > maximum:
        width *= 2
    result = []
    for run in runs:
        if run[0][1] is None:
            result.extend(run)
        else:
            result.extend(aggregate(run[i:i + width]) for i in range(0, len(run), width))
    return result, seconds * width
