# import aws_cdk as core
# from aws_cdk import assertions
# from cluster_cdk.cluster_cdk_stack import ClusterCdkStack


# example tests. To run these tests, uncomment this file along with the example
# resource in cluster_cdk/cluster_cdk_stack.py


class TestClusterCDK:
    def test_existence(self, monkeypatch):
        monkeypatch.setenv("LAB_SHORT_NAME", "MOCKLAB")
        monkeypatch.setenv("JUPYTER_HUB_IMAGE_PATH", "v1.0.0")
        monkeypatch.setenv("JUPYTER_HUB_IMAGE_TAG", "myimage.thing/my-jupyterhub")
        monkeypatch.setenv(
            "UI_IAM_ROLE", "aws-reserved/sso.amazonaws.com/PrivilagedRole"
        )
        monkeypatch.setenv("VOLUME_CRON_SCHEDULE", "0 * * * ? *")
        monkeypatch.setenv("SNAPSHOT_WARNING_DAYS", "2,1")
        monkeypatch.setenv("SNAPSHOT_GRACEPERIOD_DAYS", "1")
        monkeypatch.setenv("ADMIN_USERS", "nobody,adminguy")
        monkeypatch.setenv("PORTAL_DOMAINS", "mydomain.net")
        monkeypatch.setenv("DAYS_TILL_VOLUME_DELETION", "3")
        monkeypatch.setenv("DAYS_TILL_SNAPSHOT_DELETION", "1")
        monkeypatch.setenv(
            "NODE_DEFINITIONS",
            """
            [ core ]
            required = true
            node_type = "core"
            instance = ["t3a.large"]
            group_min_size = 1
            group_max_size = 1

            [ m6a-large ]
            node_type = "user"
            instance = ["m6a.large"]
            group_min_size = 0
            group_max_size = 5
            root_volume_size=21
            """,
        )
        monkeypatch.setenv(
            "PROFILE_DEFINITIONS",
            """
            [ "m6a.large" ]
            description = "Hello m6a.large"
            image_url = "myimage.thing/opensarlab:main"
            node = "m6a-large"
            hook_script = "default.sh"
            storage_capacity = "15Gi"
            """,
        )
        assert True

        # app = core.App()
        # stack = ClusterCdkStack(app, "cluster-cdk")
        # template = assertions.Template.from_stack(stack)

        # # print so linter is happy
        # print(template)

        # # template.has_resource_properties("AWS::SQS::Queue", {
        # #     "VisibilityTimeout": 300
        # # })
