# Gerege AI • Google бүртгэл ба Facebook Page холболт

Эхний хувилбарт нэг Google бүртгэл нэг байгууллага эзэмшинэ. Нэг байгууллага нэг Facebook Page холбоно. Хуучин салбаруудад эрх шилжүүлэхгүй. Үндсэн салбар болон Аясгалант бэлэгт аль хэдийн холбогдсон Page ашиглан шинэ байгууллага үүсгэж болох ч уг Page-г шинэ байгууллагад дахин холбох боломжгүй.

## Туршилтын орчин

1. Production-оос тусдаа, тогтвортой HTTPS хаяг, тусдаа PostgreSQL сан, туршилтын Meta App ба Page ашиглана. Түр зуурын Vercel SQLite дээр бүртгэл хаалттай.
2. Нөөц хуулбарыг сэргээж шалгасны дараа python -m alembic upgrade head ажиллуулна. 0011_self_service нь signup_workspaces, signup_tickets хүснэгт нэмнэ. Хуучин pages-ийн ID-г өөрчлөхгүй. Бүх worker ижил сан, тохиргоотой байна.
3. PUBLIC_BASE_URL нь замгүй HTTPS origin байна. APP_ORIGIN болон ALLOWED_ORIGINS-д уг origin-ийг зөв тохируулна. ENV=production, WEBHOOK_FAIL_CLOSED=1, Redis болон төслийн production шалгуурыг хэвээр мөрдөнө. SIGNUP_ENCRYPTION_KEY нь 32-оос урт, санамсаргүй, тогтвортой нууц байна. Энэ түлхүүр зөвхөн OAuth түр төлөв болон шинэ байгууллагын Facebook токеныг хамгаална. Хуучин салбарын DB_FIELD_ENCRYPTION_KEY-г хэвээр үлдээнэ. SIGNUP_ENCRYPTION_KEY-г солиход шинэ байгууллагууд Facebook эрхээ дахин холбох шаардлагатай.
4. [Google Cloud](https://console.cloud.google.com/auth/clients) дотор Web application client үүсгэнэ. Google consent screen дээр туршилтын дансаа зөвшөөрнө. GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET утгыг серверийн нууц тохиргоонд хадгална. Authorized redirect URI нь PUBLIC_BASE_URL дээр /api/signup/google/callback зам нэмсэн яг тэр URL байна. [Google OpenID Connect](https://developers.google.com/identity/openid-connect/openid-connect)
5. [Meta Developers](https://developers.facebook.com/apps/) дээр Facebook Login for Business тохируулж User Access Token төрлийг сонгоно. META_APP_ID, META_APP_SECRET, META_LOGIN_CONFIG_ID, META_VERIFY_TOKEN, META_GRAPH_API_VERSION тохируулна. Valid OAuth Redirect URI нь PUBLIC_BASE_URL дээр /api/signup/facebook/callback зам нэмсэн URL байна. Webhook нь /webhook бөгөөд messages, messaging_postbacks, feed үйл явдал хүлээн авна. pages_show_list, pages_messaging, pages_manage_metadata, pages_read_engagement зөвшөөрлөө шалгана. MANAGE эрхтэй Page л харагдана. Сэтгэгдэлд нийтэд хариулах бол pages_manage_engagement эрхийг бас шалгана. [Meta Login for Business](https://developers.facebook.com/documentation/facebook-login/facebook-login-for-business) болон [Messenger webhooks](https://developers.facebook.com/docs/messenger-platform/webhooks/) заавраар өөр байгууллагад нээхээс өмнө шаардлагатай Advanced Access, App Review, Business Verification-ийг дуусгана. Нууцлалын бодлого, өгөгдөл устгах заавар болон нөхцөлөө нийтэд харагддаг эсэхийг шалгана.
6. Нэвтрэх callback-ийн query параметр, Cookie, Authorization болон Graph хариуг серверийн лог, analytics руу бүү бич. SELF_SERVICE_ENABLED=1-ийг эхлээд зөвхөн туршилтын орчинд тохируулж дахин байршуулна. /api/signup/me дээр google_enabled, facebook_enabled хоёулаа true эсэхийг шалгана. Энэ нь тохиргоо байгааг илтгэнэ. Эрх хүчинтэйг дараах бодит туршилтаар шалгана.

## Хүлээн авах шалгалт

- Хоёр тусдаа browser profile дээр /signup-ийг нээж өөр Google бүртгэлээр орно. А дээр дэлгүүр, Б дээр карго үүсгэнэ. Гарч дахин ороход өмнөх байгууллагадаа орж, шинээр давхар үүсэхгүй. Google цонхыг цуцлахад бүртгэл үүсэхгүй.
- А, Б дээр өөр каталог оруулж, туршилтын чат, захиалга, өмнөх яриа, данс, Sheets тохиргоогоо тус тус шалгана. Нэг профайлын холбоосыг нөгөөд нээхэд өөрийнхөө өгөгдөл харагдана эсвэл 403 ирнэ. Аль ч дансанд Super Admin цэс харагдахгүй.
- Шинэ Page ашиглана. Meta дээр эрх татгалзах, MANAGE эрхгүй Page, хуучин салбартай давхардсан Page-г шалгана. Дараа нь зөв Page холбоно. Эзэн зөвшөөрөх хүртэл AI хариулахгүй. Холболтын дараа /signup дээр тухайн Page-ийн дугаар харагдана.
- AI-г асааж зөвшөөрөгдсөн туршилтын хэрэглэгчээс нэг мессеж илгээнэ. Зөвхөн өөрийн байгууллагын чатад нэг удаа бичигдэж тухайн Page-ээс хариу очно. AI-г зогсоосны дараа давтана. Зогссон үед Facebook-ийн шинэ үйл явдлыг систем боловсруулахгүй.
- Токен хүчингүй болсон бол Google эзэмшигчээр дахин орж “Facebook эрхээ шинэчлэх” товчоор ижил Page-ийн эрхийг дахин олгоно. Хуучин Page-г өөр байгууллагад шилжүүлэх үйлдэл энэ хувилбарт байхгүй.
- Домэйн солих үед PUBLIC_BASE_URL, origin жагсаалт, Google болон Meta хоёр callback, webhook, нууцлалын холбоосыг хамтад нь шинэчилж давтан шалгана.

## Буцаах

SELF_SERVICE_ENABLED=0 болгон бүх worker-ийг шинэчилбэл шинэ нэвтрэлт, шинээр холбосон Page-ийн оролт ба гаралт зогсоно. Хуучин салбаруудын webhook хэвээр байна. Одоо нэвтэрсэн байгууллагын dashboard сесс тусдаа хүчинтэй тул шаардлагатай тохиолдолд сессийг цуцална. Өмнөх хувилбар руу буцахад 0011 хүснэгтүүдийг үлдээнэ. Downgrade хийхэд эзэмшигчийн холбоос устах тул зөвхөн хоосон туршилтын санд хэрэглэнэ.

## Автомат шалгалт

Тусдаа DB_PATH зааж DATABASE_URL-ийг production руу холбоогүйг баталгаажуулна. python -m pytest -q tests/test_signup_flow.py tests/test_facebook_signup.py tests/test_signup_routing.py tests/test_e01_tenant_isolation.py tests/test_branch_flow_audit.py ажиллуулна. Эдгээр нь Google, Meta-ийн гадаад хүсэлтийг орлуулдаг. Бодит зөвшөөрөл болон Messenger хүргэлтийг дээрх заавраар баталгаажуулна.
