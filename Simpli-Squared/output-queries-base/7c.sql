-- Simpli² Base JOB | 7c | status: rewritten
SELECT COUNT(*) 
FROM movie_link AS ml,
 link_type AS lt,
 title AS t,
 name AS n,
 aka_name AS an,
 info_type AS it,
 cast_info AS ci,
 person_info AS pi
WHERE an.name IS NOT NULL
  AND (an.name LIKE '%a%' OR an.name LIKE 'A%')
  AND it.info ='mini biography'
  AND lt.link IN ('references', 'referenced in', 'features', 'featured in')
  AND n.name_pcode_cf BETWEEN 'A' AND 'F'
  AND (n.gender='m' OR (n.gender = 'f' AND n.name LIKE 'A%'))
  AND pi.note IS NOT NULL
  AND t.production_year BETWEEN 1980 AND 2010
  AND n.id = an.person_id
  AND n.id = pi.person_id
  AND ci.person_id = n.id
  AND t.id = ci.movie_id
  AND ml.linked_movie_id = t.id
  AND lt.id = ml.link_type_id
  AND it.id = pi.info_type_id
  AND pi.person_id = an.person_id
  AND pi.person_id = ci.person_id
  AND an.person_id = ci.person_id
  AND ci.movie_id = ml.linked_movie_id;

