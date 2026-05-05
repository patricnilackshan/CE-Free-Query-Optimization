-- Simpli² Base JOB | 18c | status: rewritten
SELECT COUNT(*) 
FROM movie_info_idx AS mi_idx,
 info_type AS it2,
 title AS t,
 info_type AS it1,
 name AS n,
 cast_info AS ci,
 movie_info AS mi
WHERE ci.note IN ('(writer)', '(head writer)','(written by)', '(story)',  '(story editor)')
  AND it1.info = 'genres'
  AND it2.info = 'votes'
  AND mi.info IN ('Horror', 'Action', 'Sci-Fi', 'Thriller', 'Crime', 'War')
  AND n.gender = 'm'
  AND t.id = mi.movie_id
  AND t.id = mi_idx.movie_id
  AND t.id = ci.movie_id
  AND ci.movie_id = mi.movie_id
  AND ci.movie_id = mi_idx.movie_id
  AND mi.movie_id = mi_idx.movie_id
  AND n.id = ci.person_id
  AND it1.id = mi.info_type_id
  AND it2.id = mi_idx.info_type_id;

