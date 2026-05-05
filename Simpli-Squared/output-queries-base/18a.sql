-- Simpli² Base JOB | 18a | status: rewritten
SELECT COUNT(*) 
FROM movie_info_idx AS mi_idx,
 info_type AS it2,
 title AS t,
 info_type AS it1,
 name AS n,
 cast_info AS ci,
 movie_info AS mi
WHERE ci.note IN ('(producer)',  '(executive producer)')
  AND it1.info = 'budget'
  AND it2.info = 'votes'
  AND n.gender = 'm'
  AND n.name LIKE '%Tim%'
  AND t.id = mi.movie_id
  AND t.id = mi_idx.movie_id
  AND t.id = ci.movie_id
  AND ci.movie_id = mi.movie_id
  AND ci.movie_id = mi_idx.movie_id
  AND mi.movie_id = mi_idx.movie_id
  AND n.id = ci.person_id
  AND it1.id = mi.info_type_id
  AND it2.id = mi_idx.info_type_id;

