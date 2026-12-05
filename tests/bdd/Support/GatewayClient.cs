using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;

namespace Mecanica.Bdd;

internal sealed class GatewayClient(BddSettings settings, HttpClient http)
{
    internal async Task<Guid> OpenOrderAsync(CancellationToken cancellationToken = default)
    {
        using var content = JsonContent.Create(new { settings.Seed.CustomerId, settings.Seed.VehicleId });
        var result = await SendAsync(HttpMethod.Post, "Orders", GatewayProfile.Mechanic,
            HttpStatusCode.Created, cancellationToken, content);
        var id = result.GetProperty("id").GetGuid();
        return id != Guid.Empty ? id : throw new JsonException("A abertura da OS retornou um identificador vazio.");
    }

    internal async Task<string> ReadStatusAsync(Guid id, GatewayProfile profile, CancellationToken cancellationToken = default)
    {
        var result = await SendAsync(HttpMethod.Get, $"Orders/{id:D}/status", profile, HttpStatusCode.OK, cancellationToken);
        VerifyOrderId(result, "id", id);
        return result.GetProperty("status").GetString() is { Length: > 0 } status
            ? status
            : throw new JsonException("A consulta de OS retornou um status vazio.");
    }

    internal async Task<JsonElement> ReadDetailsAsync(Guid id, CancellationToken cancellationToken = default)
    {
        var result = await SendAsync(HttpMethod.Get, $"Orders/{id:D}/details", GatewayProfile.Mechanic,
            HttpStatusCode.OK, cancellationToken);
        VerifyOrderId(result.GetProperty("order"), "order_id", id);
        return result;
    }

    internal async Task<JsonElement> ReadPaymentDetailsAsync(Guid id, CancellationToken cancellationToken = default)
    {
        var result = await SendAsync(HttpMethod.Get, $"Orders/{id:D}/payment-details", GatewayProfile.Customer,
            HttpStatusCode.OK, cancellationToken);
        VerifyOrderId(result, "order_id", id);
        return result;
    }

    private async Task<JsonElement> SendAsync(HttpMethod method, string path, GatewayProfile profile,
        HttpStatusCode expected, CancellationToken cancellationToken, HttpContent? content = null)
    {
        using var request = new HttpRequestMessage(method, new Uri(settings.Gateway, path)) { Content = content };
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", settings.GetToken(profile));
        using var response = await http.SendAsync(request, cancellationToken);
        if (response.StatusCode != expected)
            throw new HttpRequestException(
                $"{method} {path} retornou HTTP {(int)response.StatusCode}. Esperado HTTP {(int)expected}.",
                null, response.StatusCode);
        return await response.Content.ReadFromJsonAsync<JsonElement>(cancellationToken);
    }

    private static void VerifyOrderId(JsonElement result, string property, Guid expected)
    {
        if (result.GetProperty(property).GetGuid() != expected)
            throw new JsonException($"A API retornou um identificador diferente da OS {expected:D}.");
    }
}
