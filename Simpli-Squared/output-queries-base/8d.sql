-- Simpli² Base JOB | 8d | status: rewritten
SELECT COUNT(*) 
FROM aka_name AS an1,
 name AS n1,
 role_type AS rt,
 title AS t,
 company_name AS cn,
 cast_info AS ci,
 movie_companies AS mc
WHERE cn.country_code ='[us]'
  AND rt.role_t ='costume designer'
  AND an1.person_id = n1.id
  AND n1.id = ci.person_id
  AND ci.movie_id = t.id
  AND t.id = mc.movie_id
  AND mc.company_id = cn.id
  AND ci.role_id = rt.id
  AND an1.person_id = ci.person_id
  AND ci.movie_id = mc.movie_id;

