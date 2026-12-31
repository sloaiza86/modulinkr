"""Calcula la disponibilidad y el tiempo observado de los nodos y del Servidor."""
import math


def _coverage(covered, duration):
    return min(100, max(0, 100 * covered / duration))


def server_availability(cur, start, end, buckets=96):
    """Se utiliza la misma vigencia de 45 s que en el resumen local del monitor."""
    if not all(math.isfinite(v) for v in (start, end)) or not 0 < end-start <= 10*366*86400 or not 1 <= buckets <= 2000:
        raise ValueError('availability_range_invalid')
    cur.execute('''WITH params AS (SELECT %s::double precision lo, %s::double precision hi, %s::int n),
        observations AS (
            SELECT extract(epoch FROM observed_at)::double precision a, available
            FROM public.server_availability_observations, params
            WHERE observed_at >= to_timestamp(lo-45) AND observed_at < to_timestamp(hi)),
        intervals AS (
            SELECT greatest(lo,a) a, least(hi,a+45,lead(a) OVER (ORDER BY a)) z,
                   available, lo, n, (hi-lo)/n step FROM observations, params),
        pieces AS (
            SELECT i, available, least(z,lo+(i+1)*step)-greatest(a,lo+i*step) duration
            FROM intervals CROSS JOIN LATERAL generate_series(greatest(0,floor((a-lo)/step)::int),
                least(n-1,ceil((z-lo)/step)::int-1)) i
            WHERE z>a AND available IS NOT NULL)
        SELECT i, coalesce(sum(duration) FILTER (WHERE available),0), sum(duration)
        FROM pieces GROUP BY i''', (start, end, buckets))
    values = {int(i): (float(up), float(covered)) for i, up, covered in cur.fetchall()}
    cur.execute('SELECT extract(epoch FROM min(observed_at)) FROM public.server_availability_observations')
    first = cur.fetchone()[0]
    first = float(first) if first is not None else math.inf
    width = (end - start) / buckets
    bars = []
    for i in range(buckets):
        up, covered = values.get(i, (0, 0))
        percentage = _coverage(up, covered) if covered else None
        until = start + (i + 1) * width
        bars.append(dict(startMs=(start + i * width) * 1000, endMs=until * 1000,
                         percentage=percentage, coverage=_coverage(covered, width) if until > first else None,
                         availableSeconds=up, coveredSeconds=covered,
                         state='unknown' if percentage is None else 'available' if percentage == 100
                         else 'unavailable' if percentage == 0 else 'interrupted'))
    covered = sum(row['coveredSeconds'] for row in bars)
    up = sum(row['availableSeconds'] for row in bars)
    return dict(bars=bars, percentage=_coverage(up, covered) if covered else None,
                coverage=_coverage(covered, end-start) if end > first else None, coveredSeconds=covered,
                periodSeconds=end-start, startMs=start*1000, endMs=end*1000)


def node_availability(cur, start, end, buckets=96):
    if not all(math.isfinite(v) for v in (start,end)) or not 0 < end-start <= 10*366*86400 or not 1 <= buckets <= 2000:
        raise ValueError('availability_range_invalid')
    cur.execute('''WITH params AS (SELECT %s::double precision lo,%s::double precision hi,%s::int n),
    raw AS (
      SELECT extract(epoch FROM observed_at)::double precision a,
        least(extract(epoch FROM valid_until),extract(epoch FROM lead(observed_at) OVER(ORDER BY observed_at,sample_id)))::double precision z,
        expected_nodes total,known_nodes known,available_nodes up FROM node_availability_observations,params
        WHERE observed_at>=to_timestamp(lo-35) AND observed_at<to_timestamp(hi)),
    counts AS (
      SELECT greatest(a,lo) a,least(z,hi) z,lo,hi,n,(hi-lo)/n step,
        total,up,known
      FROM raw,params),
    pieces AS (
      SELECT i,total,up,known,least(z,lo+(i+1)*step)-greatest(a,lo+i*step) duration
      FROM counts CROSS JOIN LATERAL generate_series(greatest(0,floor((a-lo)/step)::int),least(n-1,ceil((z-lo)/step)::int-1)) i
      WHERE z>a)
    SELECT i,sum(duration*up),sum(duration*total),
      coalesce(sum(duration) FILTER(WHERE known=total AND total>0),0)
      FROM pieces GROUP BY i ORDER BY i''',(start,end,buckets))
    values={int(row[0]):tuple(map(float,row[1:])) for row in cur.fetchall()}
    cur.execute('''WITH params AS (SELECT %s::double precision lo,%s::double precision hi,%s::int n),
    seed AS (
      SELECT lo a,''::text sample_id,coalesce(
        (SELECT expected_nodes FROM node_availability_observations WHERE observed_at<=to_timestamp(lo) ORDER BY observed_at DESC,sample_id DESC LIMIT 1),
        (SELECT expected_nodes FROM node_availability_observations WHERE observed_at>to_timestamp(lo) ORDER BY observed_at,sample_id LIMIT 1),0) total FROM params),
    population AS (
      SELECT a,sample_id,total FROM seed UNION ALL
      SELECT extract(epoch FROM observed_at)::double precision,sample_id::text,expected_nodes
        FROM node_availability_observations,params WHERE observed_at>=to_timestamp(lo) AND observed_at<to_timestamp(hi)),
    ranges AS (
      SELECT a,lead(a,1,hi) OVER(ORDER BY a,sample_id) z,total,lo,hi,n,(hi-lo)/n step FROM population,params),
    pieces AS (
      SELECT i,total,least(z,lo+(i+1)*step)-greatest(a,lo+i*step) duration
      FROM ranges CROSS JOIN LATERAL generate_series(greatest(0,floor((a-lo)/step)::int),least(n-1,ceil((z-lo)/step)::int-1)) i
      WHERE z>a)
    SELECT i,sum(duration*total) FROM pieces GROUP BY i ORDER BY i''',(start,end,buckets))
    expected={int(row[0]):float(row[1]) for row in cur.fetchall()}
    width=(end-start)/buckets
    result=[]
    for index in range(buckets):
        up,_,covered=values.get(index,(0,0,0))
        total=expected.get(index,0)
        percentage=min(100,max(0,100*up/total)) if total>0 else None
        if percentage is not None:
            if math.isclose(percentage,0,abs_tol=0.00001): percentage=0
            elif math.isclose(percentage,100,rel_tol=0,abs_tol=0.00001): percentage=100
        result.append(dict(startMs=(start+index*width)*1000,endMs=(start+(index+1)*width)*1000,
                           percentage=percentage,coverage=_coverage(covered,width) if total else None,
                           availableNodeSeconds=up,expectedNodeSeconds=total,
                           coveredSeconds=covered,state='unknown' if percentage is None else 'available' if percentage==100 else 'unavailable' if percentage==0 else 'interrupted'))
    total=sum(row['expectedNodeSeconds'] for row in result)
    covered=sum(row['coveredSeconds'] for row in result)
    return dict(percentage=100*sum(row['availableNodeSeconds'] for row in result)/total if total else None,bars=result,
                coverage=_coverage(covered,end-start) if total else None,coveredSeconds=covered,periodSeconds=end-start,
                startMs=start*1000,endMs=end*1000)
