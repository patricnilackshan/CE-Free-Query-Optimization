-- Simpli² Base JOB | 5b | status: rewritten
SELECT COUNT(*) 
FROM movie_companies AS mc,
 company_type AS ct,
 title AS t,
 info_type AS it,
 movie_info AS mi
WHERE ct.kind = 'production companies'
  AND mc.note LIKE '%(VHS)%'
  AND mc.note LIKE '%(USA)%'
  AND mc.note LIKE '%(1994)%'
  AND mi.info IN ('USA','America')
  AND t.production_year > 2010
  AND t.id = mi.movie_id
  AND t.id = mc.movie_id
  AND mc.movie_id = mi.movie_id
  AND ct.id = mc.company_type_id
  AND it.id = mi.info_type_id;

