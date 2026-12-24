-- Row counts used to check a backup against the live database.
SELECT 'books ' || count(*) FROM api_book;
SELECT 'users ' || count(*) FROM sms_auth_customuser;
SELECT 'library_entries ' || count(*) FROM api_libraryentry;
SELECT 'reading_days ' || count(*) FROM api_readingday;
