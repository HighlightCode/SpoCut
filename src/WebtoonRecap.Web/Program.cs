using WebtoonRecap.Core;
using WebtoonRecap.Web.Components;

var builder = WebApplication.CreateBuilder(args);

// Blazor Server (Interactive Server 렌더 모드: UI 이벤트가 SignalR 로 서버에서 처리됨)
builder.Services.AddRazorComponents()
    .AddInteractiveServerComponents();

// AutoRAG 클라이언트, GPT Image, 이미지 스티처, 파이프라인
builder.Services.AddWebtoonRecap(builder.Configuration);
builder.Services.AddScoped<WebtoonRecap.Web.Services.WorksCache>();

var app = builder.Build();

if (!app.Environment.IsDevelopment())
{
    app.UseExceptionHandler("/Error", createScopeForErrors: true);
    app.UseHsts();
}

app.UseHttpsRedirection();

// 런타임에 생성되는 wwwroot/recaps/** 이미지는 빌드 타임 MapStaticAssets 대상이 아니므로 별도 서빙
app.UseStaticFiles();
app.UseAntiforgery();

app.MapStaticAssets();
app.MapRazorComponents<App>()
    .AddInteractiveServerRenderMode();

app.Run();
