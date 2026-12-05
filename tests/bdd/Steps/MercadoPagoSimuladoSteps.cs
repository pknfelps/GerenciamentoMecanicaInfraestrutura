using System.Globalization;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;
using Reqnroll;

namespace Mecanica.Bdd;

[Binding]
public sealed class MercadoPagoSimuladoSteps : IDisposable
{
    private const string Token = "bdd-local-access-token";
    private readonly Guid chargeId = Guid.NewGuid();
    private MercadoPagoStub simulator = null!;
    private HttpClient provider = null!;
    private string orderId = null!;

    [Given("que o simulador criou uma order para uma cobrança de R$ 180,00 em BRL")]
    public async Task CriarOrderAsync()
    {
        simulator = new MercadoPagoStub(Token);
        provider = new HttpClient { BaseAddress = simulator.BaseAddress };
        provider.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", Token);
        var created = await CriarAsync("180.00");
        orderId = created.GetProperty("id").GetString()!;
        Assert.That(orderId, Is.Not.Empty);
        var replay = await CriarAsync("180.00");
        Assert.That(replay.GetProperty("id").GetString(), Is.EqualTo(orderId));
        var pending = await provider.GetFromJsonAsync<JsonElement>($"v1/orders/{orderId}");
        Assert.That(pending.GetProperty("status").GetString(), Is.EqualTo("created"));
    }

    [When("a cobrança simulada é confirmada pelo webhook")]
    public async Task ConfirmarAsync()
    {
        using var gateway = new HttpClient(new TestGateway(async (request, token) =>
        {
            Assert.That(request.Method, Is.EqualTo(HttpMethod.Post));
            Assert.That(request.RequestUri!.PathAndQuery, Is.EqualTo($"/hom/webhooks/mercado-pago?data.id={orderId}&type=order"));
            Assert.That(request.Headers.GetValues("x-signature").Single(), Does.Match(@"^ts=\d+,v1=[a-f0-9]{64}$"));
            var body = await request.Content!.ReadFromJsonAsync<JsonElement>(token);
            Assert.That(body.GetProperty("id").GetString(), Is.EqualTo($"bdd-{chargeId:N}"));
            Assert.That(body.GetProperty("data").GetProperty("id").GetString(), Is.EqualTo(orderId));
            Assert.That(body.GetProperty("action").GetString(), Is.EqualTo("order.processed"));
            return TestGateway.Json(HttpStatusCode.OK, new { });
        }))
        {
            BaseAddress = new Uri("http://gateway.test/hom/")
        };
        await simulator.ConfirmAsync(chargeId, 180m, "BRL", gateway, "bdd-local-signature-key");
    }

    [Then("a mesma order está quitada em R$ 180,00 em BRL")]
    public async Task ConsultarOrderQuitadaAsync()
    {
        var paid = await provider.GetFromJsonAsync<JsonElement>($"v1/orders/{orderId}");
        Assert.Multiple(() =>
        {
            Assert.That(paid.GetProperty("id").GetString(), Is.EqualTo(orderId));
            Assert.That(paid.GetProperty("external_reference").GetGuid(), Is.EqualTo(chargeId));
            Assert.That(paid.GetProperty("status").GetString(), Is.EqualTo("processed"));
            Assert.That(paid.GetProperty("currency").GetString(), Is.EqualTo("BRL"));
            Assert.That(decimal.Parse(paid.GetProperty("total_paid_amount").GetString()!, CultureInfo.InvariantCulture),
                Is.EqualTo(180m));
            Assert.That(paid.GetProperty("transactions").GetProperty("payments")[0].GetProperty("status_detail").GetString(),
                Is.EqualTo("accredited"));
        });
    }

    private async Task<JsonElement> CriarAsync(string amount)
    {
        using var request = new HttpRequestMessage(HttpMethod.Post, "v1/orders")
        {
            Content = JsonContent.Create(new
            {
                type = "qr",
                external_reference = chargeId,
                total_amount = amount,
                config = new { qr = new { mode = "dynamic", external_pos_id = "BDD-POS" } },
                transactions = new { payments = new[] { new { amount } } }
            })
        };
        request.Headers.Add("x-idempotency-key", chargeId.ToString("D"));
        using var response = await provider.SendAsync(request);
        Assert.That(response.StatusCode, Is.EqualTo(HttpStatusCode.Created));
        return await response.Content.ReadFromJsonAsync<JsonElement>();
    }

    public void Dispose()
    {
        provider?.Dispose();
        simulator?.Dispose();
    }
}
