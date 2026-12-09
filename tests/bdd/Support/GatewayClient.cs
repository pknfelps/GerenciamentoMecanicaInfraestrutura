using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;

namespace Mecanica.Bdd;

internal sealed class GatewayClient(BddSettings settings, HttpClient http)
{
    internal async Task<Guid> OpenOrderAsync(CancellationToken cancellationToken = default)
    {
        var result = await ReadAsync(HttpMethod.Post, "Orders", GatewayProfile.Mechanic,
            HttpStatusCode.Created, cancellationToken, new { settings.Seed.CustomerId, settings.Seed.VehicleId });
        var id = result.GetProperty("id").GetGuid();
        return id != Guid.Empty ? id : throw new JsonException("A abertura da OS retornou um identificador vazio.");
    }

    internal Task<JsonElement> ReadCustomerAsync(CancellationToken token = default) =>
        ReadFixtureAsync("Customers", settings.Seed.CustomerId, token);

    internal Task<JsonElement> ReadVehicleAsync(CancellationToken token = default) =>
        ReadFixtureAsync("Vehicles", settings.Seed.VehicleId, token);

    internal Task<JsonElement> ReadServiceAsync(CancellationToken token = default) =>
        ReadFixtureAsync("Catalog", settings.Seed.ServiceId, token);

    internal Task<JsonElement> ReadMaterialAsync(CancellationToken token = default) =>
        ReadFixtureAsync("Stock", settings.Seed.MaterialId, token);

    internal Task StartDiagnosisAsync(Guid id) => UpdateOrderAsync(id, "diagnosis/start");

    internal Task AddServiceAsync(Guid id) => AddItemAsync(id, "services", settings.Seed.ServiceId, 1);

    internal Task AddMaterialAsync(Guid id, int quantity) => AddItemAsync(id, "materials", settings.Seed.MaterialId, quantity);

    internal Task CompleteDiagnosisAsync(Guid id) => UpdateOrderAsync(id, "diagnosis/complete", HttpStatusCode.Accepted);

    internal Task StartExecutionAsync(Guid id) => UpdateOrderAsync(id, "execution/start");

    internal Task CompleteExecutionAsync(Guid id) => UpdateOrderAsync(id, "execution/complete");

    internal Task DeliverAsync(Guid id) => UpdateOrderAsync(id, "delivery");

    internal async Task DecideQuoteAsync(Guid id, int version, bool approved)
    {
        var result = await ReadAsync(HttpMethod.Patch, $"Orders/{id:D}/quotes/{version}/decision", GatewayProfile.Customer,
            HttpStatusCode.OK, default, new { approved });
        VerifyOrderId(result, "order_id", id);
        if (result.GetProperty("quote_version").GetInt32() != version ||
            result.GetProperty("status").GetString() != (approved ? "APPROVED" : "REJECTED"))
            throw new JsonException($"A decisão retornada não corresponde ao orçamento {version} da OS {id:D}.");
    }

    internal async Task<string> ReadStatusAsync(Guid id, GatewayProfile profile, CancellationToken cancellationToken = default)
    {
        var result = await ReadAsync(HttpMethod.Get, $"Orders/{id:D}/status", profile, HttpStatusCode.OK, cancellationToken);
        VerifyOrderId(result, "id", id);
        return result.GetProperty("status").GetString() is { Length: > 0 } status
            ? status
            : throw new JsonException("A consulta de OS retornou um status vazio.");
    }

    internal async Task<JsonElement> ReadDetailsAsync(Guid id, CancellationToken cancellationToken = default)
    {
        var result = await ReadAsync(HttpMethod.Get, $"Orders/{id:D}/details", GatewayProfile.Mechanic,
            HttpStatusCode.OK, cancellationToken);
        VerifyOrderId(result.GetProperty("order"), "order_id", id);
        return result;
    }

    internal async Task<JsonElement> ReadPaymentDetailsAsync(Guid id, CancellationToken cancellationToken = default)
    {
        var result = await ReadAsync(HttpMethod.Get, $"Orders/{id:D}/payment-details", GatewayProfile.Customer,
            HttpStatusCode.OK, cancellationToken);
        VerifyOrderId(result, "order_id", id);
        return result;
    }

    private async Task<JsonElement> ReadFixtureAsync(string path, Guid id, CancellationToken token)
    {
        var response = await ReadAsync(HttpMethod.Get, $"{path}?id={id:D}", GatewayProfile.Mechanic,
            HttpStatusCode.OK, token);
        return response.EnumerateArray().SingleOrDefault(item => item.GetProperty("id").GetGuid() == id) is
            { ValueKind: JsonValueKind.Object } fixture
            ? fixture
            : throw new JsonException($"{path} não retornou o registro de teste {id:D}.");
    }

    private async Task UpdateOrderAsync(Guid id, string action, HttpStatusCode expected = HttpStatusCode.NoContent)
    {
        using var response = await SendAsync(HttpMethod.Patch, $"Orders/{id:D}/{action}", GatewayProfile.Mechanic,
            expected, default);
    }

    private async Task AddItemAsync(Guid orderId, string collection, Guid id, int quantity)
    {
        using var response = await SendAsync(HttpMethod.Post, $"Orders/{orderId:D}/{collection}",
            GatewayProfile.Mechanic, HttpStatusCode.OK, default, new { id, value = quantity });
    }

    private async Task<JsonElement> ReadAsync(HttpMethod method, string path, GatewayProfile profile,
        HttpStatusCode expected, CancellationToken token, object? body = null)
    {
        using var response = await SendAsync(method, path, profile, expected, token, body);
        return await response.Content.ReadFromJsonAsync<JsonElement>(token);
    }

    private async Task<HttpResponseMessage> SendAsync(HttpMethod method, string path, GatewayProfile profile,
        HttpStatusCode expected, CancellationToken token, object? body = null)
    {
        using var request = new HttpRequestMessage(method, new Uri(settings.Gateway, path));
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", settings.GetToken(profile));
        if (body is not null)
            request.Content = JsonContent.Create(body);

        var response = await http.SendAsync(request, token);
        if (response.StatusCode == expected)
            return response;

        var status = response.StatusCode;
        response.Dispose();
        throw new HttpRequestException(
            $"{method} {path} retornou HTTP {(int)status}. Esperado HTTP {(int)expected}.", null, status);
    }

    private static void VerifyOrderId(JsonElement result, string property, Guid expected)
    {
        if (result.GetProperty(property).GetGuid() != expected)
            throw new JsonException($"A API retornou um identificador diferente da OS {expected:D}.");
    }
}
