-- Simpli² Base JOB | 3b | status: rewritten
SELECT COUNT(*) 
FROM movie_keyword AS mk,
 keyword AS k,
 title AS t,
 movie_info AS mi
WHERE k.keyword LIKE '%sequel%'
  AND mi.info IN ('Bulgaria')
  AND t.production_year > 2010
  AND t.id = mi.movie_id
  AND t.id = mk.movie_id
  AND mk.movie_id = mi.movie_id
  AND k.id = mk.keyword_id;

