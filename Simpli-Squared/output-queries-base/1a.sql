-- Simpli² Base JOB | 1a | status: rewritten
SELECT COUNT(*) 
FROM movie_info_idx AS mi_idx,
 info_type AS it,
 title AS t,
 company_type AS ct,
 movie_companies AS mc
WHERE ct.kind = 'production companies'
  AND it.info = 'top 250 rank'
  AND mc.note NOT LIKE '%(as Metro-Goldwyn-Mayer Pictures)%'
  AND (mc.note LIKE '%(co-production)%'   OR mc.note LIKE '%(presents)%')
  AND ct.id = mc.company_type_id
  AND t.id = mc.movie_id
  AND t.id = mi_idx.movie_id
  AND mc.movie_id = mi_idx.movie_id
  AND it.id = mi_idx.info_type_id;

