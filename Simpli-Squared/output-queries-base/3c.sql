-- Simpli² Base JOB | 3c | status: rewritten
SELECT COUNT(*) 
FROM movie_keyword AS mk,
 keyword AS k,
 title AS t,
 movie_info AS mi
WHERE k.keyword LIKE '%sequel%'
  AND mi.info IN ('Sweden','Norway','Germany','Denmark','Swedish','Denish','Norwegian', 'German','USA','American')
  AND t.production_year > 1990
  AND t.id = mi.movie_id
  AND t.id = mk.movie_id
  AND mk.movie_id = mi.movie_id
  AND k.id = mk.keyword_id;

