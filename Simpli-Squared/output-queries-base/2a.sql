-- Simpli² Base JOB | 2a | status: rewritten
SELECT COUNT(*) 
FROM movie_companies AS mc,
 company_name AS cn,
 title AS t,
 keyword AS k,
 movie_keyword AS mk
WHERE cn.country_code ='[de]'
  AND k.keyword ='character-name-in-title'
  AND cn.id = mc.company_id
  AND mc.movie_id = t.id
  AND t.id = mk.movie_id
  AND mk.keyword_id = k.id
  AND mc.movie_id = mk.movie_id;

