-- 2026-12-26  Clear the seeded "SAMPLE REEL" placeholder thumbnail.
--
-- /media/showreel-sample.jpg was seeded as the banner film's poster. Once a
-- real film is uploaded it keeps covering that film with a "BOSSBRAND SAMPLE
-- REEL" card until playback starts. Clearing it makes the website show the
-- real film's first frame until a proper thumbnail is set in the CRM
-- (Banner slides -> Thumbnail).
--
-- Only touches rows still holding the placeholder, and only where the film is
-- no longer the sample film the placeholder belongs to. Data only, idempotent,
-- safe to re-run. Works on MySQL 8 and MariaDB.

UPDATE hero_video_slides
   SET poster_url = NULL
 WHERE poster_url = '/media/showreel-sample.jpg'
   AND video_url <> '/media/showreel-sample.mp4';

-- The site-settings fallback (used only when no slide is active).
-- Derived table: MySQL won't let an UPDATE read the table it is updating.
UPDATE site_settings
   SET value = NULL
 WHERE `key` = 'hero_slide_video_poster'
   AND value = '/media/showreel-sample.jpg'
   AND COALESCE((SELECT v FROM (SELECT value AS v FROM site_settings
                                 WHERE `key` = 'hero_slide_video_url') AS cur), '')
       <> '/media/showreel-sample.mp4';

SELECT CONCAT('sample thumbnails left: ',
       (SELECT COUNT(*) FROM hero_video_slides WHERE poster_url = '/media/showreel-sample.jpg')) AS result;
