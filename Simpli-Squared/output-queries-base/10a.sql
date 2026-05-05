-- Simpli² Base JOB | 10a | status: rewritten
SELECT COUNT(*) 
FROM movie_companies AS mc,
 company_type AS ct,
 company_name AS cn,
 title AS t,
 role_type AS rt,
 char_name AS chn,
 cast_info AS ci
WHERE ci.note LIKE '%(voice)%'
  AND ci.note LIKE '%(uncredited)%'
  AND cn.country_code = '[ru]'
  AND rt.role_t = 'actor'
  AND t.production_year > 2005
  AND t.id = mc.movie_id
  AND t.id = ci.movie_id
  AND ci.movie_id = mc.movie_id
  AND chn.id = ci.person_role_id
  AND rt.id = ci.role_id
  AND cn.id = mc.company_id
  AND ct.id = mc.company_type_id;

