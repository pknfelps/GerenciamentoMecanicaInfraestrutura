using System.Net;
using System.Text.Json;

namespace Mecanica.Bdd;

public sealed class GatewayTests
{
    [Test]
    public void ConfigurationKeepsTheStageAndSelectsTheProfileAndFixtureIds()
    {
        var values = TestGateway.EnvironmentValues();
        var settings = BddSettings.FromEnvironment(key => values.GetValueOrDefault(key));

        Assert.Multiple(() =>
        {
            Assert.That(settings.Gateway.AbsoluteUri, Is.EqualTo("https://gateway.test/hom/"));
            Assert.That(settings.GetToken(GatewayProfile.Mechanic), Is.EqualTo("local-mechanic"));
            Assert.That(settings.GetToken(GatewayProfile.Customer), Is.EqualTo("local-customer"));
            Assert.That(settings.Seed, Is.EqualTo(new OrderSeed(Guid.Parse(values["BDD_CUSTOMER_ID"]),
                Guid.Parse(values["BDD_VEHICLE_ID"]), Guid.Parse(values["BDD_SERVICE_ID"]), Guid.Parse(values["BDD_MATERIAL_ID"]))));
        });
    }

    [TestCase("BDD_MECHANIC_TOKEN", "")]
    [TestCase("BDD_CUSTOMER_TOKEN", "")]
    [TestCase("BDD_VEHICLE_ID", "00000000-0000-0000-0000-000000000000")]
    [TestCase("BDD_GATEWAY_URL", "/hom")]
    public void InvalidConfigurationNamesTheInputThatNeedsCorrection(string key, string value)
    {
        var values = TestGateway.EnvironmentValues();
        values[key] = value;
        var error = Assert.Throws<InvalidOperationException>(() => BddSettings.FromEnvironment(name => values.GetValueOrDefault(name)));
        Assert.That(error!.Message, Does.Contain(key));
    }

    [Test]
    public async Task UsesTheMechanicForDetailsAndTheCustomerForPaymentDetails()
    {
        var orderId = Guid.NewGuid();
        using var http = new HttpClient(new TestGateway((request, _) =>
        {
            var path = request.RequestUri!.AbsolutePath;
            Assert.That(request.Method, Is.EqualTo(HttpMethod.Get));
            if (path == $"/hom/Orders/{orderId:D}/details")
            {
                Assert.That(request.Headers.Authorization?.Parameter, Is.EqualTo("local-mechanic"));
                return Task.FromResult(TestGateway.Json(HttpStatusCode.OK, new { order = new { order_id = orderId } }));
            }

            Assert.That(path, Is.EqualTo($"/hom/Orders/{orderId:D}/payment-details"));
            Assert.That(request.Headers.Authorization?.Parameter, Is.EqualTo("local-customer"));
            return Task.FromResult(TestGateway.Json(HttpStatusCode.OK, new { order_id = orderId, charge = (object?)null }));
        }));
        var gateway = new GatewayClient(TestGateway.Settings(), http);

        var detail = await gateway.ReadDetailsAsync(orderId);
        var payment = await gateway.ReadPaymentDetailsAsync(orderId);

        Assert.That(detail.GetProperty("order").GetProperty("order_id").GetGuid(), Is.EqualTo(orderId));
        Assert.That(payment.GetProperty("charge").ValueKind, Is.EqualTo(JsonValueKind.Null));
    }

    [Test]
    public void AStatusFromAnotherOrderIsRejected()
    {
        using var http = new HttpClient(new TestGateway((_, _) => Task.FromResult(
            TestGateway.Json(HttpStatusCode.OK, new { id = Guid.NewGuid(), status = "Received" }))));
        var gateway = new GatewayClient(TestGateway.Settings(), http);

        Assert.ThrowsAsync<JsonException>(() => gateway.ReadStatusAsync(Guid.NewGuid(), GatewayProfile.Customer));
    }
}
