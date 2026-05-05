-- Simpli² Base JOB | 32b | status: rewritten
SELECT COUNT(*) 
FROM movie_keyword AS mk,
 keyword AS k,
 title AS t1,
 movie_link AS ml,
 link_type AS lt,
 title AS t2
WHERE k.keyword ='character-name-in-title'
  AND mk.keyword_id = k.id
  AND t1.id = mk.movie_id
  AND ml.movie_id = t1.id
  AND ml.linked_movie_id = t2.id
  AND lt.id = ml.link_type_id;

