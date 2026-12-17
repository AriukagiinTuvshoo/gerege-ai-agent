# Гэрэгэ AI · Meta App Review-д бэлтгэх

Энэ нь шалгуулах материалын төсөл. Meta шийдвэр гаргаагүй. Гэрэгэ AI-г хувь хүн эрхэлдэг тул бизнесийн баталгаажуулалтад байхгүй компанийн нэр, гэрчилгээ оруулж болохгүй.

## 1. Хаяг ба холбоо

Шинэ хувилбар байршуулсны дараа нэвтрээгүй хөтчөөс дараах хуудсыг шалгана. App Dashboard → App settings → Basic хэсэгт нэр таарсан талбарт тавина.

- [Privacy Policy](https://ai-agent-person-liart.vercel.app/privacy)
- [Terms of Service](https://ai-agent-person-liart.vercel.app/terms)
- [User data deletion instructions URL](https://ai-agent-person-liart.vercel.app/data-deletion) — Instructions URL сонгоно. Энэ нь signed request хүлээх Callback URL биш. Хэрэв зөвхөн callback сонголттой бол түр зогсооно. Facebook хэрэглэгчийн app-scoped ID-г Page ID, Messenger sender ID гэж үзээд мэдээлэл устгаж болохгүй.
- Facebook Login for Business → Valid OAuth Redirect URI нь https://ai-agent-person-liart.vercel.app/api/signup/facebook/callback
- Messenger webhook нь https://ai-agent-person-liart.vercel.app/webhook. Verify token-ийг зөвхөн нууц тохиргооноос оруулна. Нийтэд харуулах бичлэгт бүү оруул.
- Холбоо барих имэйлээр туршилтын хүсэлт хүлээн авч хариулж чадахаа шалгана. SYSTEM админ устгалын хүсэлтэд салбар, эзэмшигчийг баталгаажуулж, холболтын мэдээлэл, экспорт, интеграц бүрийг шалгаж, хийсэн болон үлдсэн алхмыг хүсэлт өгсөн хүнд мэдэгдэнэ. Хадгалалтын хугацаа ба хариуцагчийг бодитоор баталсны дараа бодлогод тусгана.

## 2. Ямар зөвшөөрөл авах вэ?

Business Verification нь Advanced Access-д шаардлагатай. Эзэмшигч өөрийн Meta бүртгэлд санал болгосон баталгаажуулалтын төрлийг шалгаж, шаардсан бодит нотлох баримтаа оруулна. Бусдын Page-д үйлчлэхэд Tech Provider болон Access Verification алхам гарвал мөн дуусгана. Хэрэв хувь хүний нотлох баримт дэмжихгүй бол Meta-ийн заавраар зөвшөөрсөн хуулийн хэлбэрээ шийдэх хүртэл зөвхөн аппын эрхтэй хүмүүсээр туршина.

Эхний хүсэлтийг Messenger-ийн орж ирсэн яриагаар хязгаарлана. Дараах англи эхийг зөвхөн бичлэг дээр баталсан үйлдэлд тохируулан ашиглана.

| Permission | Purpose and visible evidence |
|---|---|
| pages_show_list | The workspace owner chooses a Page they manage. The picker lists eligible Pages and their IDs after Facebook Login for Business. |
| pages_read_engagement | We read Page metadata to display the category alongside the name and ID so owners can distinguish similarly named Pages. Show the category in the picker. |
| pages_manage_metadata | After an owner confirms a Page, we subscribe the app to messages and messaging postbacks for that Page. Show the connection and a received webhook through the inbox. |
| pages_messaging | A customer initiates a Messenger conversation. The connected Page replies to a product enquiry and the owner can see that conversation in the inbox. |

Дөрвөн эрхтэй шинэ холболт зөвхөн messages, messaging_postbacks хүснэ. Сэтгэгдлийн feed-д pages_read_user_content, pages_manage_engagement эрхийг мөн авч шалгах шаардлагатай. Одоо байгаа холболтын хуучин захиалгыг автоматаар арилгахгүй. Instagram, сурталчилгаа, сэтгэгдлийн автомат хариуг энэ хүсэлтээр авахгүй.

## 3. Reviewer walkthrough ба дэлгэцийн бичлэг

1. Open https://ai-agent-person-liart.vercel.app/signup in a clean browser. Sign in with an approved Google account, create a new workspace, then select “Facebook-ээр үргэлжлүүлэх” (Continue with Facebook).
2. Complete the Meta consent flow with a test Page you manage. Show the requested permissions. Choose the test Page by name, category and ID. Show that the connected Page is paused.
3. Enable AI replies after checking the consent box. From a separate authorized test profile, send “Үнэ хэд вэ?” to this test Page in Messenger. Show the Page reply, then the same message under “Чат & Туршилт” → “Шууд чат” (Live chat) in the workspace dashboard.
4. Return to /signup and choose “AI хариултыг зогсоох” (Pause AI replies). Verify a new enquiry no longer triggers a reply. Repeat with another eligible test Page in a separate workspace to confirm isolation.

Бичлэгт бодит салбарын өгөгдөл, нууц үг, OAuth code, токен, хэрэглэгчийн нэр гаргахгүй. Нэг удаа ашигласан Page дахин шинэ байгууллагад холбогдохгүй. Шалгагчид тусдаа сул туршилтын Page болон Google нэвтрэх боломж бэлдэж, нэвтрэлтийг шинээр шалгана. Туршилтын эрхийг зөвхөн Meta-ийн хамгаалагдсан талбараар дамжуулна. Дэлгэцийн тайлбарыг англиар оруулж, үзүүлж чадаагүй зөвшөөрлийг бүү илгээ.

## 4. Илгээх шийдвэр

App Review → Permissions and Features хэсэгт шаардагдах эрхийг сонгож Data Handling Questions-д хостинг, AI, төлбөр, Sheets, n8n-ийн бодит хэрэглээг тусгана. Эзэмшигч нууцлалын бодлого, нөхцөл, өгөгдлийн хадгалалт, шалгагчийн нэвтрэлт болон бичлэгийг шалгасны дараа Submit for Review сонгоно. Шийдвэр ирсний дараа зөвшөөрөл бүрийн access level болон App mode-ийг тусад нь шалгана.

[App Review](https://developers.facebook.com/docs/app-review/) · [Permissions](https://developers.facebook.com/docs/permissions/) · [Data deletion](https://developers.facebook.com/docs/development/create-an-app/app-dashboard/data-deletion-callback/) · [App Dashboard](https://developers.facebook.com/apps/1899866607698820/)
