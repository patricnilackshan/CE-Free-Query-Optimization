-- Simpli² Base JOB | 12c | status: rewritten
SELECT COUNT(*) 
FROM movie_info_idx AS mi_idx,
 info_type AS it2,
 title AS t,
 company_type AS ct,
 company_name AS cn,
 info_type AS it1,
 movie_companies AS mc,
 movie_info AS mi
WHERE cn.country_code = '[us]'
  AND ct.kind = 'production companies'
  AND it1.info = 'genres'
  AND it2.info = 'rating'
  AND mi.info IN ('Drama',  'Horror', 'Western',  'Family')
  AND mi_idx.info > '7.0'
  AND t.production_year BETWEEN 2000 AND 2010
  AND t.id = mi.movie_id
  AND t.id = mi_idx.movie_id
  AND mi.info_type_id = it1.id
  AND mi_idx.info_type_id = it2.id
  AND t.id = mc.movie_id
  AND ct.id = mc.company_type_id
  AND cn.id = mc.company_id
  AND mc.movie_id = mi.movie_id
  AND mc.movie_id = mi_idx.movie_id
  AND mi.movie_id = mi_idx.movie_id;

