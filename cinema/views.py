from datetime import datetime

from django.db.models import Count, F
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from cinema.models import (
    Genre,
    Actor,
    CinemaHall,
    Movie,
    MovieSession,
    Order,
)

from cinema.pagination import OrderPagination

from cinema.serializers import (
    GenreSerializer,
    ActorSerializer,
    CinemaHallSerializer,
    MovieSerializer,
    MovieSessionCreateUpdateSerializer,
    MovieSessionSerializer,
    MovieSessionListSerializer,
    MovieDetailSerializer,
    MovieSessionDetailSerializer,
    MovieListSerializer,
    OrderListSerializer,
    OrderSerializer,
)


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
    queryset = Movie.objects.all()
    serializer_class = MovieSerializer

    def get_serializer_class(self):
        if self.action == "list":
            return MovieListSerializer

        if self.action == "retrieve":
            return MovieDetailSerializer

        return MovieSerializer

    def get_queryset(self):
        queryset = self.queryset

        if self.action == "list":

            actors_filter = self.request.query_params.get("actors")
            genres_filter = self.request.query_params.get("genres")
            title_filter = self.request.query_params.get("title")
            if actors_filter:
                queryset = queryset.filter(
                    actors__id__in=self._parse_filter_params(actors_filter)
                ).distinct()

            if genres_filter:
                queryset = queryset.filter(
                    genres__id__in=self._parse_filter_params(genres_filter)
                ).distinct()

            if title_filter:
                queryset = queryset.filter(title__icontains=title_filter)

        queryset = queryset.prefetch_related("actors", "genres")

        return queryset

    @staticmethod
    def _parse_filter_params(params):
        return [
            int(param.strip())
            for param
            in params.split(",")
            if param.isnumeric()
        ]


class MovieSessionViewSet(viewsets.ModelViewSet):
    queryset = MovieSession.objects.all()
    serializer_class = MovieSessionSerializer

    def get_serializer_class(self):
        if self.action == "list":
            return MovieSessionListSerializer

        if self.action == "retrieve":
            return MovieSessionDetailSerializer

        if self.action in ["create", "update", "partial_update"]:
            return MovieSessionCreateUpdateSerializer

        return MovieSessionSerializer

    def get_queryset(self):
        queryset = self.queryset

        if self.action == "list":
            queryset = queryset.annotate(available=(
                F("cinema_hall__rows")
                * F("cinema_hall__seats_in_row")
                - Count("tickets")
            ))

            date_filter = self.request.query_params.get("date")
            movie_filter = self.request.query_params.get("movie")

            if self._valid_date(date_filter):
                queryset = queryset.filter(
                    show_time__contains=datetime.strptime(
                        date_filter, "%Y-%m-%d"
                    ).date()
                )
                print(datetime.strptime(date_filter, "%Y-%m-%d"))

            if movie_filter and movie_filter.isnumeric():
                queryset = queryset.filter(movie__id=movie_filter)

        return queryset.select_related("movie", "cinema_hall")

    @staticmethod
    def _valid_date(date):
        valid = True
        try:
            datetime.strptime(date, "%Y-%m-%d")
        except Exception:
            valid = False
        return valid


class OrderViewSet(viewsets.ModelViewSet):
    queryset = Order.objects.all()
    serializer_class = OrderSerializer
    pagination_class = OrderPagination
    permission_classes = [IsAuthenticated]

    def get_serializer_class(self):
        if self.action == "list":
            return OrderListSerializer
        return super().get_serializer_class()

    def get_queryset(self):
        user = self.request.user
        queryset = self.queryset
        queryset = queryset.filter(user=user)

        if self.action == "list":
            queryset = queryset.prefetch_related(
                "tickets__movie_session__movie",
                "tickets__movie_session__cinema_hall"
            )
        return queryset

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)
