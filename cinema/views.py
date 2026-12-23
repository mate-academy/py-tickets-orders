from datetime import date

from django.db.models import Count, F, QuerySet
from django.utils.dateparse import parse_date
from rest_framework import mixins, serializers, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated

from cinema.models import (
    Actor,
    CinemaHall,
    Genre,
    Movie,
    MovieSession,
    Order,
)
from cinema.serializers import (
    ActorSerializer,
    CinemaHallSerializer,
    GenreSerializer,
    MovieDetailSerializer,
    MovieListSerializer,
    MovieSerializer,
    MovieSessionAvailabilitySerializer,
    MovieSessionDetailSerializer,
    MovieSessionSerializer,
    OrderListSerializer,
    OrderSerializer,
)


def params_to_ints(name: str, value: str) -> list[int]:
    try:
        return [int(str_id) for str_id in value.split(",")]
    except ValueError:
        raise ValidationError({name: "Use ids separated by commas."})


def query_to_date(value: str) -> date:
    try:
        parsed_date = parse_date(value)
    except ValueError:
        parsed_date = None
    if parsed_date is None:
        raise ValidationError({"date": "Use the year-month-day format."})
    return parsed_date


class GenreViewSet(viewsets.ModelViewSet):
    queryset = Genre.objects.all()
    serializer_class = GenreSerializer


class ActorViewSet(viewsets.ModelViewSet):
    queryset = Actor.objects.all()
    serializer_class = ActorSerializer


class CinemaHallViewSet(viewsets.ModelViewSet):
    queryset = CinemaHall.objects.all()
    serializer_class = CinemaHallSerializer


class MovieViewSet(viewsets.ModelViewSet):
    queryset = Movie.objects.prefetch_related("genres", "actors")
    serializer_class = MovieSerializer

    def get_queryset(self) -> QuerySet:
        queryset = super().get_queryset()
        title = self.request.query_params.get("title")
        genres = self.request.query_params.get("genres")
        actors = self.request.query_params.get("actors")

        if title:
            queryset = queryset.filter(title__icontains=title)
        if genres:
            queryset = queryset.filter(
                genres__id__in=params_to_ints("genres", genres)
            )
        if actors:
            queryset = queryset.filter(
                actors__id__in=params_to_ints("actors", actors)
            )

        return queryset.distinct()

    def get_serializer_class(self) -> type[serializers.Serializer]:
        if self.action == "list":
            return MovieListSerializer

        if self.action == "retrieve":
            return MovieDetailSerializer

        return MovieSerializer


class MovieSessionViewSet(viewsets.ModelViewSet):
    queryset = MovieSession.objects.select_related("movie", "cinema_hall")
    serializer_class = MovieSessionSerializer

    def get_queryset(self) -> QuerySet:
        queryset = super().get_queryset()
        show_date = self.request.query_params.get("date")
        movie = self.request.query_params.get("movie")

        if show_date:
            queryset = queryset.filter(
                show_time__date=query_to_date(show_date)
            )
        if movie:
            queryset = queryset.filter(
                movie_id__in=params_to_ints("movie", movie)
            )
        if self.action == "list":
            queryset = queryset.annotate(
                tickets_available=(
                    F("cinema_hall__rows") * F("cinema_hall__seats_in_row")
                    - Count("tickets")
                )
            )

        return queryset

    def get_serializer_class(self) -> type[serializers.Serializer]:
        if self.action == "list":
            return MovieSessionAvailabilitySerializer

        if self.action == "retrieve":
            return MovieSessionDetailSerializer

        return MovieSessionSerializer


class OrderViewSet(
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Order.objects.prefetch_related(
        "tickets__movie_session__movie",
        "tickets__movie_session__cinema_hall",
    )
    serializer_class = OrderSerializer
    pagination_class = PageNumberPagination
    permission_classes = (IsAuthenticated,)

    def get_queryset(self) -> QuerySet:
        return super().get_queryset().filter(user=self.request.user)

    def get_serializer_class(self) -> type[serializers.Serializer]:
        if self.action == "list":
            return OrderListSerializer

        return OrderSerializer

    def perform_create(self, serializer: OrderSerializer) -> None:
        serializer.save(user=self.request.user)
